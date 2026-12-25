"""
Synthetic world: a portfolio of micro-entrepreneurs (retail partners) and how they respond.

This module plays the role of "reality". It
  * generates partners with realistic-looking profiles (all synthetic),
  * simulates their daily transactions, failures and earnings,
  * gives each partner a HIDDEN true cause of performance (healthy, low liquidity,
    device issue ...) that the worker must infer from data,
  * decides how partners react to the worker's interventions.

The worker can only talk to the world through:
  * observe()      -> transaction data up to yesterday (like a data warehouse)
  * tickets_until()-> support tickets (like a CRM)
  * send()         -> deliver an intervention on a channel (like WhatsApp/IVR APIs)
  * human_review() -> hand a case to the human team
Ground truth (true_cause, effects) is only used by the evaluation code.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np

from .config import (CAUSES, COMMISSION_PER_TXN, FAILURE_REASONS, FLOAT_SERVICES,
                     SERVICES, WorldConfig)
from .errors import ChannelOutage, PermanentChannelError, TransientChannelError

S, R = len(SERVICES), len(FAILURE_REASONS)
AEPS, DMT = 0, 1
INSUFF, BIO, NET, OTHER = 0, 1, 2, 3
COMMISSION = np.array(COMMISSION_PER_TXN)
FLOAT_MASK = np.array(FLOAT_SERVICES)

# Base transactions/day per service by area tier (synthetic assumption)
TIER_LAMBDA = {
    "rural":      [8.0, 2.0, 2.0, 3.0, 1.0],
    "semi_urban": [5.0, 3.0, 3.0, 4.0, 1.5],
    "urban":      [2.0, 4.0, 5.0, 6.0, 1.0],
}

# Probability that an intervention FIXES the hidden cause (the hidden "truth").
# The worker starts with its own expert priors (skills.py) that differ from this
# and must learn from outcomes.
TRUE_EFFECT = {
    "low_liquidity":      {"liquidity_guidance": .35, "credit_line_referral": .55, "field_visit": .30, "commission_booster": .05},
    "device_issue":       {"device_troubleshoot": .35, "device_replacement": .85, "field_visit": .50},
    "narrow_service_mix": {"cross_sell_training": .45, "field_visit": .40, "commission_booster": .10},
    "demand_decline":     {"commission_booster": .25, "cross_sell_training": .20, "field_visit": .30, "recognition_message": .05},
    "inactive":           {"reactivation_call": .20, "field_visit": .45, "commission_booster": .15},
    "not_activated":      {"onboarding_kit": .35, "reactivation_call": .25, "field_visit": .55},
}
MISMATCH_EFFECT = 0.03
SURVEY_CODE = {"low_liquidity": "1", "device_issue": "2", "demand_decline": "3", "inactive": "4",
               "narrow_service_mix": "5", "not_activated": "4", "grievance": "6", "fraud_risk": "3"}

STATES = {
    "Bihar": ["Patna", "Muzaffarpur", "Gaya", "Darbhanga"],
    "Uttar Pradesh": ["Lucknow", "Varanasi", "Gorakhpur", "Bareilly"],
    "Madhya Pradesh": ["Bhopal", "Panna", "Satna", "Rewa"],
    "Rajasthan": ["Jaipur", "Alwar", "Bikaner"],
    "Jharkhand": ["Ranchi", "Dhanbad", "Hazaribagh"],
    "Maharashtra": ["Nagpur", "Nashik", "Latur"],
    "West Bengal": ["Malda", "Bardhaman", "Siliguri"],
}
LANG = {"Maharashtra": "Marathi", "West Bengal": "Bengali"}
FIRST = ["Ramesh", "Sunita", "Amit", "Pooja", "Rakesh", "Anita", "Suresh", "Kavita", "Manoj", "Rekha",
         "Vikas", "Seema", "Ajay", "Neha", "Deepak", "Priya", "Sanjay", "Meena", "Rahul", "Geeta",
         "Arjun", "Lakshmi", "Imran", "Farah", "Gurpreet", "Joseph", "Mohan", "Savita", "Nitin", "Asha"]
LAST = ["Kumar", "Devi", "Singh", "Yadav", "Sharma", "Gupta", "Prasad", "Patel", "Khan", "Mishra",
        "Verma", "Das", "Pawar", "Mandal", "Sahu", "Thakur", "Ansari", "Jadhav", "Roy", "Chauhan"]
SHOP = ["Kirana Store", "Mobile Point", "Digital Seva Kendra", "General Store", "Cyber Cafe",
        "Medical Store", "Photocopy Centre", "Telecom"]


@dataclass
class Partner:
    pid: str
    name: str
    shop_name: str
    state: str
    district: str
    tier: str
    language: str
    phone_masked: str
    onboard_day: int
    has_whatsapp: bool
    invalid_number: bool


@dataclass
class Hidden:
    cause: str = "healthy"
    onset_day: int = 0
    mult: float = 1.0
    growth: float = 1.0
    target_mult: float = 1.0
    recovering: bool = False
    boost_until: int = -1
    opted_out: bool = False
    under_review: bool = False
    pending: str | None = None


class World:
    def __init__(self, cfg: WorldConfig | None = None):
        self.cfg = cfg or WorldConfig()
        self.rng = np.random.default_rng(self.cfg.seed)
        self.P = self.cfg.n_partners
        self.D = (self.cfg.baseline_weeks + self.cfg.agent_weeks) * 7
        self.agent_start_day = self.cfg.baseline_weeks * 7
        self.start = dt.date.fromisoformat(self.cfg.start_date)
        self.day = 0
        self.partners: list[Partner] = []
        self.hidden: list[Hidden] = []
        self.base_lambda = np.zeros((self.P, S))
        self.enabled = np.ones((self.P, S), dtype=bool)
        # history arrays: what actually happened (the "warehouse")
        self.succ = np.zeros((self.D, self.P, S), dtype=np.int32)
        self.fail = np.zeros((self.D, self.P, S, R), dtype=np.int32)
        self.dmt_value = np.zeros((self.D, self.P))
        self.dmt_night = np.zeros((self.D, self.P), dtype=np.int32)
        self.reported = np.ones((self.D, self.P), dtype=bool)   # False = row missing in the feed
        self.cause_log = np.empty((self.D, self.P), dtype=object)  # ground truth per day
        self.tickets: list[dict] = []
        self.pending_fixes: list[tuple[int, int, str, str]] = []  # (day, p, action, cause)
        self.messages_this_week = np.zeros(self.P, dtype=int)
        self.inbox: list[dict] = []          # partner replies, read by the worker
        self.log: list[dict] = []            # ground-truth log of interventions (for evaluation)
        self._generate_partners()

    # ------------------------------------------------------------------ setup
    def date(self, day: int) -> dt.date:
        return self.start + dt.timedelta(days=int(day))

    def _generate_partners(self):
        rng = self.rng
        probs = {"healthy": .58, "low_liquidity": .08, "device_issue": .07, "narrow_service_mix": .10,
                 "demand_decline": .06, "inactive": .06, "not_activated": .015, "fraud_risk": .015,
                 "grievance": .025}
        names, p = list(probs), np.array(list(probs.values()))
        p = p / p.sum()
        tiers = rng.choice(["rural", "semi_urban", "urban"], self.P, p=[.35, .40, .25])
        states = list(STATES)
        for i in range(self.P):
            st = states[rng.integers(len(states))]
            tier = str(tiers[i])
            fn, ln = FIRST[rng.integers(len(FIRST))], LAST[rng.integers(len(LAST))]
            cause = str(rng.choice(names, p=p))
            onboard = -int(rng.integers(60, 900))
            if cause == "not_activated":
                onboard = int(rng.integers(20 * 7, 25 * 7))
            self.partners.append(Partner(
                pid=f"P{i + 1:04d}", name=f"{fn} {ln}", shop_name=f"{ln} {SHOP[rng.integers(len(SHOP))]}",
                state=st, district=STATES[st][rng.integers(len(STATES[st]))], tier=tier,
                language=LANG.get(st, "Hindi"), phone_masked=f"9{rng.integers(1, 9)}XXXXXX{rng.integers(10, 99)}",
                onboard_day=onboard, has_whatsapp=bool(rng.random() < .88), invalid_number=bool(rng.random() < .01)))
            skill = float(rng.lognormal(0, .45))
            self.base_lambda[i] = np.array(TIER_LAMBDA[tier]) * skill
            h = Hidden(growth=float(rng.uniform(.995, 1.015)))
            if cause == "narrow_service_mix":
                keep = np.argsort(-self.base_lambda[i])[: rng.integers(1, 3)]
                self.enabled[i] = False
                self.enabled[i, keep] = True
            else:
                if rng.random() < .4:  # many partners don't offer every service
                    self.enabled[i, rng.integers(2, S)] = False
            if cause in ("healthy", "narrow_service_mix"):
                h.cause = cause
                h.onset_day = 0
            elif cause == "not_activated":
                h.cause, h.onset_day, h.mult = cause, onboard, 0.0
            else:
                h.cause = "healthy"
                h.onset_day = int(rng.integers(6 * 7, 23 * 7))
                h.pending = cause  # becomes active at onset_day
            self.hidden.append(h)

    # ------------------------------------------------------------------ dynamics
    def _start_problem(self, p: int, cause: str, day: int):
        h = self.hidden[p]
        h.cause, h.onset_day, h.recovering = cause, day, False
        if cause == "inactive":
            h.mult = 0.0
        if cause == "grievance":
            self._ticket(p, day, "commission_not_received")

    def _ticket(self, p, day, category):
        self.tickets.append({"ticket_id": f"T{len(self.tickets) + 1:05d}", "pid": self.partners[p].pid,
                             "day": int(day), "category": category, "status": "open"})

    def _weekly_update(self, day: int):
        rng = self.rng
        self.messages_this_week[:] = 0
        live = day >= self.agent_start_day
        for p, h in enumerate(self.hidden):
            c = h.cause
            if c == "healthy":
                if h.recovering:
                    h.mult += (h.target_mult - h.mult) * .35
                    if abs(h.mult - h.target_mult) < .05:
                        h.recovering = False
                else:
                    h.mult = float(np.clip(h.mult * h.growth * rng.lognormal(0, .05), .5, 1.8))
                if live and not h.under_review and rng.random() < self.cfg.new_problem_weekly_hazard:
                    self._start_problem(p, str(rng.choice(
                        ["low_liquidity", "device_issue", "demand_decline", "inactive", "fraud_risk"],
                        p=[.3, .25, .25, .17, .03])), day)
            elif c == "low_liquidity":
                h.mult *= .97
            elif c == "device_issue":
                h.mult *= .98
            elif c == "demand_decline":
                h.mult = max(.25, h.mult * .95)
            elif c == "grievance":
                h.mult *= .96
                if rng.random() < .3:
                    self._ticket(p, day + int(rng.integers(0, 7)), "commission_not_received")
            if c == "device_issue" and rng.random() < .1:
                self._ticket(p, day + int(rng.integers(0, 7)), "device_not_working")
            # small natural recovery (so the control group is not static)
            if c in ("low_liquidity", "device_issue", "demand_decline", "inactive") and rng.random() < .02:
                self._fix(p, day)

    def _fix(self, p: int, day: int):
        h = self.hidden[p]
        was = h.cause
        h.cause, h.recovering, h.target_mult = "healthy", True, max(1.0, h.target_mult)
        if was in ("inactive", "not_activated"):
            h.mult = .4
        if was == "narrow_service_mix":
            off = np.where(~self.enabled[p])[0]
            if len(off):
                best = off[np.argmax(self.base_lambda[p, off])]
                self.enabled[p, best] = True

    def step(self):
        """Simulate one day of transactions."""
        d, rng = self.day, self.rng
        if d % 7 == 0:
            self._weekly_update(d)
        for p, h in enumerate(self.hidden):  # scheduled onsets
            if getattr(h, "pending", None) and d >= h.onset_day:
                self._start_problem(p, h.pending, d)
                h.pending = None
        for (fd, p, action, cause) in [x for x in self.pending_fixes if x[0] == d]:
            if self.hidden[p].cause == cause:
                self._fix(p, d)
        self.pending_fixes = [x for x in self.pending_fixes if x[0] != d]

        mult = np.array([h.mult for h in self.hidden])
        boost = np.array([1.12 if h.boost_until >= d else 1.0 for h in self.hidden])
        active = np.array([self.partners[p].onboard_day <= d and h.cause not in ("inactive", "not_activated")
                           for p, h in enumerate(self.hidden)])
        weekday = self.date(d).weekday()
        wf = .65 if weekday == 6 else 1.0
        lam = self.base_lambda * self.enabled * (mult * boost * active * wf)[:, None]
        causes = [h.cause for h in self.hidden]
        fraud = np.array([c == "fraud_risk" and not self.hidden[i].under_review for i, c in enumerate(causes)])
        lam[fraud, DMT] = self.base_lambda[fraud, DMT] * 3.0 + 2
        attempts = rng.poisson(lam * rng.lognormal(0, .15, lam.shape))

        rates = np.zeros((self.P, S, R))
        rates[:, :, NET], rates[:, :, OTHER] = .03, .01
        rates[:, FLOAT_MASK, INSUFF] = .01
        rates[:, AEPS, BIO] = .02
        liq = np.array([c == "low_liquidity" for c in causes])
        dev = np.array([c == "device_issue" for c in causes])
        rates[np.ix_(liq, FLOAT_MASK, [INSUFF])] = .35
        rates[dev, AEPS, BIO] = .30
        remaining = attempts.copy()
        for r in range(R):
            cond = np.clip(rates[:, :, r] / np.maximum(1 - rates[:, :, :r].sum(-1), 1e-9), 0, 1)
            f = rng.binomial(remaining, cond)
            self.fail[d, :, :, r] = f
            remaining -= f
        self.succ[d] = remaining
        avg_val = np.where(fraud, 6500.0, 2500.0)
        self.dmt_value[d] = attempts[:, DMT] * avg_val * rng.lognormal(0, .2, self.P)
        self.dmt_night[d] = rng.binomial(attempts[:, DMT], np.where(fraud, .4, .03))
        self.cause_log[d] = causes
        # data-feed delays (failure injection): some partners' rows missing for this day
        week_live = (d - self.agent_start_day) // 7 + 1
        if d >= self.agent_start_day and week_live in self.cfg.data_delay_weeks:
            self.reported[d] = rng.random(self.P) > .3
        self.day += 1

    def run_until(self, day: int):
        while self.day < min(day, self.D):
            self.step()

    # ------------------------------------------------------------------ worker-facing API
    def observe(self) -> dict:
        """Everything a data warehouse would give: data up to yesterday, no hidden state."""
        t = self.day
        return {"day": t, "succ": self.succ[:t], "fail": self.fail[:t], "dmt_value": self.dmt_value[:t],
                "dmt_night": self.dmt_night[:t], "reported": self.reported[:t],
                "enabled_observed": (self.succ[max(0, t - 56):t].sum(0) + self.fail[max(0, t - 56):t].sum((0, 3))) > 0}

    def tickets_until(self, day: int) -> list[dict]:
        return [t for t in self.tickets if t["day"] < day]

    def profiles(self) -> list[dict]:
        return [vars(p).copy() for p in self.partners]

    def send(self, pid: str, channel: str, action: str, message: str, day: int, cost: float = 0.0) -> dict:
        """Deliver an intervention. May raise channel errors like a real provider API."""
        p = int(pid[1:]) - 1
        part, h, rng = self.partners[p], self.hidden[p], self.rng
        week_live = (day - self.agent_start_day) // 7 + 1
        if channel == "whatsapp" and week_live in self.cfg.whatsapp_outage_weeks:
            raise ChannelOutage("whatsapp provider outage (HTTP 503)")
        if channel in ("whatsapp", "sms", "ivr_call") and part.invalid_number:
            raise PermanentChannelError("invalid or disconnected number")
        if channel == "whatsapp" and not part.has_whatsapp:
            raise PermanentChannelError("partner not on WhatsApp")
        if channel != "field_visit" and rng.random() < self.cfg.channel_transient_error_rate:
            raise TransientChannelError("timeout from channel provider")

        self.messages_this_week[p] += 1
        fatigue = self.messages_this_week[p] > 2
        if rng.random() < (.06 if fatigue else .004):
            h.opted_out = True
        read = channel == "field_visit" or rng.random() < (.55 if channel == "sms" else .75) * (.5 if fatigue else 1)
        if h.opted_out:
            self.inbox.append({"pid": pid, "day": day + 1, "text": "STOP"})
            read = False
        result = {"delivered": True, "read": bool(read), "revealed_cause": None}
        cause = h.cause
        if read and action == "diagnostic_survey" and rng.random() < .55:
            self.inbox.append({"pid": pid, "day": day + int(rng.integers(1, 3)), "text": SURVEY_CODE.get(cause, "7")})
        if channel == "field_visit":
            result["revealed_cause"] = cause  # field officer reports what they saw
        if action == "commission_booster":
            h.boost_until = day + 14
        if action == "recognition_message" and cause == "healthy":
            h.growth = min(h.growth + .003, 1.03)
        if read and action not in ("diagnostic_survey",):
            prob = TRUE_EFFECT.get(cause, {}).get(action, MISMATCH_EFFECT if cause in TRUE_EFFECT else 0.0)
            if rng.random() < prob:
                self.pending_fixes.append((day + int(rng.integers(2, 7)), p, action, cause))
        self.log.append({"day": day, "pid": pid, "action": action, "channel": channel, "true_cause": cause,
                         "read": bool(read), "cost": cost})
        return result

    def human_review(self, pid: str, reason: str, day: int) -> None:
        """Human team takes the case. Fraud gets frozen for review; grievances usually get resolved."""
        p = int(pid[1:]) - 1
        h = self.hidden[p]
        if h.cause == "fraud_risk":
            h.under_review = True
        elif h.cause == "grievance" and self.rng.random() < .85:
            self.pending_fixes.append((day + int(self.rng.integers(3, 8)), p, "human_review", "grievance"))
            for t in self.tickets:
                if t["pid"] == pid:
                    t["status"] = "resolved"
        self.log.append({"day": day, "pid": pid, "action": "human_review", "channel": "human",
                         "true_cause": h.cause, "read": True, "cost": 0.0, "reason": reason})

    def read_inbox(self, day: int) -> list[dict]:
        msgs = [m for m in self.inbox if m["day"] <= day]
        self.inbox = [m for m in self.inbox if m["day"] > day]
        return msgs

    # ------------------------------------------------------------------ ground truth (evaluation only)
    def true_cause(self, pid: str, day: int | None = None) -> str:
        p = int(pid[1:]) - 1
        if day is None:
            return self.hidden[p].cause
        return self.cause_log[min(day, self.day - 1), p]

    def earnings(self) -> np.ndarray:
        """Daily commission earned per partner: shape (days_so_far, P)."""
        return (self.succ[: self.day] * COMMISSION).sum(-1)
