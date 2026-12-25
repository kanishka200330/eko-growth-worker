"""
POLICY GATE: rules the worker cannot override.

Every proposed action passes through PolicyGate.check() and the channel gateway refuses
to send anything without an ALLOW decision issued by this gate. Keeping the rules outside
the reasoning code is the same idea as NVIDIA NemoClaw/OpenShell enforcing policy from
outside the agent: even a buggy planner or a misbehaving model cannot break them.

Outcomes: ALLOW, DENY (skip, maybe retry next cycle) or ESCALATE (a human must decide).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from .config import HUMAN_ONLY_CAUSES, WorkerConfig
from .messaging import content_violations

ALLOW, DENY, ESCALATE = "allow", "deny", "escalate"


@dataclass
class Decision:
    verdict: str
    reasons: list[str] = field(default_factory=list)
    token: str = ""

    @property
    def allowed(self):
        return self.verdict == ALLOW


@dataclass
class Budget:
    digital_contacts: int = 0
    field_visits: int = 0
    incentive_spent: float = 0.0


class PolicyGate:
    SECRET = "policy-gate"   # stands in for a signing key held only by the gate

    def __init__(self, cfg: WorkerConfig, memory):
        self.cfg, self.memory = cfg, memory
        self.budget = Budget()
        self.violations_blocked: dict[str, int] = {}

    def new_cycle(self):
        self.budget = Budget()

    def _block(self, reason):
        self.violations_blocked[reason] = self.violations_blocked.get(reason, 0) + 1

    def check(self, plan, cause: str, message: str, day: int, approved: bool = False,
              data_fresh: bool = True) -> Decision:
        cfg, pid = self.cfg, plan.pid
        facts = self.memory.facts(pid)
        reasons = []
        # --- hard stops (DENY) ---
        if not data_fresh:
            reasons.append("stale data: no new outreach on incomplete data")
        if facts.get("opted_out") == "1" and plan.channel != "field_visit":
            reasons.append("partner opted out of messages")
        if cause in HUMAN_ONLY_CAUSES:
            reasons.append(f"{cause} cases are human-only")
        last = self.memory.last_action_day(pid)
        if last is not None and day - last < cfg.cooldown_days_after_action and plan.action != "diagnostic_survey":
            reasons.append("cool-down after previous action")
        if plan.channel != "field_visit" and self.memory.messages_in_window(pid, day) >= cfg.max_messages_per_partner_per_week:
            reasons.append("weekly message cap reached for partner")
        if plan.channel == "field_visit" and self.budget.field_visits >= cfg.max_field_visits_per_week:
            reasons.append("field-visit capacity used up this week")
        if plan.channel != "field_visit" and self.budget.digital_contacts >= cfg.max_digital_contacts_per_week:
            reasons.append("digital contact capacity used up this week")
        if plan.cost > 0 and self.budget.incentive_spent + plan.cost > cfg.incentive_budget_per_week:
            reasons.append("weekly incentive budget exhausted")
        bad = content_violations(message, approved_incentive=plan.cost > 0)
        reasons += [f"content: {b}" for b in bad]
        if reasons:
            for r in reasons:
                self._block(r.split(":")[0])
            if cause in HUMAN_ONLY_CAUSES:
                return Decision(ESCALATE, reasons)
            return Decision(DENY, reasons)
        # --- needs a human (ESCALATE) ---
        if plan.cost > cfg.incentive_needs_approval_above and not approved:
            return Decision(ESCALATE, [f"cost ₹{plan.cost:.0f} above auto-approval limit ₹{cfg.incentive_needs_approval_above:.0f}"])
        if self.memory.failed_attempts(pid) >= cfg.max_attempts_before_escalation:
            return Decision(ESCALATE, [f"{cfg.max_attempts_before_escalation} interventions failed in a row"])
        # --- allowed: reserve capacity and sign ---
        if plan.channel == "field_visit":
            self.budget.field_visits += 1
        else:
            self.budget.digital_contacts += 1
        self.budget.incentive_spent += plan.cost
        return Decision(ALLOW, ["all checks passed"], self.sign(pid, plan.action, day))

    def sign(self, pid, action, day) -> str:
        return hashlib.sha256(f"{self.SECRET}|{pid}|{action}|{day}".encode()).hexdigest()[:16]

    def verify(self, token, pid, action, day) -> bool:
        return token == self.sign(pid, action, day)
