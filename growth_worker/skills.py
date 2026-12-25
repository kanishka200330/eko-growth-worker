"""
SKILLS / PLAYBOOK: the interventions the worker can use, and how it learns which work.

Each cause has candidate actions with an *expert prior* success rate (a guess written by
a human). After every follow-up the worker records success/failure and updates a Beta
distribution per (cause, action). Action choice uses Thompson sampling, so the worker
keeps exploring a little while mostly using what works. This is the "adapt its approach"
loop (similar in spirit to Hermes Agent's skills-and-memory learning loop).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

ACTIONS = {
    #  action                 channel        cost ₹  what happens
    "diagnostic_survey":    ("whatsapp",     0,    "Ask the partner a 1-tap question about what changed"),
    "liquidity_guidance":   ("whatsapp",     0,    "Explain instant wallet top-up and peak-hour float planning"),
    "credit_line_referral": ("whatsapp",     0,    "Refer to a working-capital / float credit product"),
    "device_troubleshoot":  ("ivr_call",     0,    "Guided call: clean scanner, update RD service, re-register device"),
    "device_replacement":   ("field_visit",  1500, "Ship / swap a certified biometric device"),
    "cross_sell_training":  ("whatsapp",     0,    "Short video + steps to start the service peers in the district earn most from"),
    "commission_booster":   ("whatsapp",     200,  "Time-bound extra commission for the next 14 days"),
    "reactivation_call":    ("ivr_call",     0,    "Call to understand the break and restart transacting"),
    "onboarding_kit":       ("whatsapp",     0,    "First-transaction walkthrough and test transaction"),
    "field_visit":          ("field_visit",  300,  "Field officer visits the shop"),
    "recognition_message":  ("whatsapp",     0,    "Recognise progress and share next growth milestone"),
}

PLAYBOOK = {  # cause -> {action: expert prior success rate}
    "low_liquidity":      {"liquidity_guidance": .50, "credit_line_referral": .40, "field_visit": .40},
    "device_issue":       {"device_troubleshoot": .50, "device_replacement": .70, "field_visit": .40},
    "narrow_service_mix": {"cross_sell_training": .40, "commission_booster": .30, "field_visit": .30},
    "demand_decline":     {"commission_booster": .30, "cross_sell_training": .30, "recognition_message": .20, "field_visit": .30},
    "inactive":           {"reactivation_call": .35, "commission_booster": .30, "field_visit": .40},
    "not_activated":      {"onboarding_kit": .40, "reactivation_call": .30, "field_visit": .40},
}
PRIOR_STRENGTH = 4.0
GROWTH_ACTIONS = [a for a in ACTIONS if a != "diagnostic_survey"]


@dataclass
class Plan:
    pid: str
    cause: str
    action: str
    channel: str
    cost: float
    steps: list[str]
    target: str
    followup_day: int
    expected_success: float

    def as_dict(self):
        return vars(self).copy()


class SkillLibrary:
    def __init__(self, memory, rng: np.random.Generator, use_learning=True, use_diagnosis=True):
        self.memory, self.rng = memory, rng
        self.use_learning, self.use_diagnosis = use_learning, use_diagnosis

    def posterior(self, cause: str, action: str) -> tuple[float, float]:
        prior = PLAYBOOK.get(cause, {}).get(action, .1)
        a0, b0 = prior * PRIOR_STRENGTH, (1 - prior) * PRIOR_STRENGTH
        s, f = self.memory.skill_counts(cause, action) if self.use_learning else (0, 0)
        return a0 + s, b0 + f

    def expected(self, cause, action) -> float:
        a, b = self.posterior(cause, action)
        return a / (a + b)

    def choose(self, cause: str, exclude: set[str] = frozenset(), allow_field: bool = True) -> str | None:
        if not self.use_diagnosis:  # ablation: no diagnosis -> random growth action
            options = [a for a in GROWTH_ACTIONS if a not in exclude and (allow_field or ACTIONS[a][0] != "field_visit")]
            return str(self.rng.choice(options)) if options else None
        options = [a for a in PLAYBOOK.get(cause, {}) if a not in exclude
                   and (allow_field or ACTIONS[a][0] != "field_visit")]
        if not options:
            return None
        if not self.use_learning:
            return max(options, key=lambda a: PLAYBOOK[cause][a])
        samples = {a: self.rng.beta(*self.posterior(cause, a)) for a in options}  # Thompson sampling
        return max(samples, key=samples.get)


def build_plan(pid, cause, action, row, day, followup_days, expected) -> Plan:
    """Turn an action into a personalised, measurable action plan."""
    ch, cost, _ = ACTIONS[action]
    w7, peer_w = row.earn_7, row.peer_earn_28 / 4
    target_w = max(w7 * 1.2, min(peer_w, w7 * 1.5) if w7 > 0 else peer_w * .5)
    steps = {
        "diagnostic_survey": ["Ask partner what changed (1-tap reply)", "Re-diagnose with the answer"],
        "liquidity_guidance": ["Share instant top-up steps", "Suggest topping up before 10am peak", "Check failed-txn rate in 7 days"],
        "credit_line_referral": ["Share float-credit eligibility link", "Confirm interest", "Track insufficient-balance failures"],
        "device_troubleshoot": ["IVR: clean scanner + update RD service", "Test transaction", "Track biometric failures"],
        "device_replacement": ["Raise replacement request (needs approval)", "Field team swaps device", "Track biometric failures"],
        "cross_sell_training": ["Send 2-min video for the top service in district", "Offer test transaction", "Track new-service usage"],
        "commission_booster": ["Activate 14-day booster", "Remind at day 7", "Compare weekly earnings"],
        "reactivation_call": ["Call to understand the break", "Agree restart date", "Check transactions in 7 days"],
        "onboarding_kit": ["Send first-transaction walkthrough", "Do a test transaction together", "Check first live transaction"],
        "field_visit": ["Field officer visits shop", "Record root cause", "Agree next step"],
        "recognition_message": ["Recognise progress", "Share next milestone", "Track weekly earnings"],
    }[action]
    target = (f"weekly earnings from ₹{w7:,.0f} to ₹{target_w:,.0f}" if cause not in ("inactive", "not_activated")
              else "at least 3 active days in the week after follow-up")
    # The booster lifts earnings only while it runs (14 days). Judging it during that window
    # rewarded the booster for a temporary bump (metric gaming), so we judge 7 days AFTER it ends.
    if action == "commission_booster":
        followup_days += 7
    return Plan(pid, cause, action, ch, float(cost), steps, target, day + followup_days, round(expected, 2))
