"""
DIAGNOSE: explain WHY a partner is inactive or underperforming.

1. Rule-based evidence scoring produces ranked hypotheses with evidence (fast, auditable).
2. Facts learnt from conversations (survey replies, field-officer reports) override rules.
3. When the top hypothesis is uncertain, an LLM may be asked to adjudicate using a
   compact context card (optional; validated; falls back to rules on any failure).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .config import CAUSES

SURVEY_ANSWERS = {"1": "low_liquidity", "2": "device_issue", "3": "demand_decline", "4": "inactive",
                  "5": "narrow_service_mix", "6": "grievance"}


@dataclass
class Diagnosis:
    pid: str
    cause: str
    confidence: float
    evidence: list[str] = field(default_factory=list)
    alternatives: dict[str, float] = field(default_factory=dict)
    source: str = "rules"   # rules | memory | llm

    def as_dict(self):
        return {"cause": self.cause, "confidence": round(self.confidence, 2), "evidence": self.evidence,
                "alternatives": {k: round(v, 2) for k, v in self.alternatives.items()}, "source": self.source}


def rule_hypotheses(r, cfg) -> list[tuple[str, float, str]]:
    """Return (cause, score 0-1, evidence) for every signal that fires."""
    h = []
    tickets = r.open_tickets or ""
    if "commission_not_received" in tickets:
        h.append(("grievance", .90, f"open complaint: commission not received"))
    if r.night_share > .20 and (r.dmt_value_ratio > 1.8 or r.dmt_count_ratio > 2.5 or r.dmt_avg_value > 4500):
        h.append(("fraud_risk", .85, f"{r.night_share:.0%} of money transfers at night; avg transfer ₹{r.dmt_avg_value:,.0f} "
                                     f"({r.dmt_value_ratio:.1f}x own history), count {r.dmt_count_ratio:.1f}x"))
    if r.lifetime_txns == 0 and r.age_days > 7:
        h.append(("not_activated", .90, f"onboarded {int(r.age_days)} days ago, zero transactions"))
    elif r.days_since_last_txn >= cfg.inactive_days:
        h.append(("inactive", .90, f"no transactions for {int(r.days_since_last_txn)} days"))
    if r.insuff_share > cfg.failure_share_threshold:
        h.append(("low_liquidity", min(.95, .60 + r.insuff_share), f"{r.insuff_share:.0%} of wallet-based transactions failed: insufficient balance"))
    if r.bio_share > cfg.failure_share_threshold:
        s = min(.95, .60 + r.bio_share) + (.05 if "device_not_working" in tickets else 0)
        h.append(("device_issue", s, f"{r.bio_share:.0%} of AePS withdrawals failed biometric check"
                                     + ("; device complaint open" if "device_not_working" in tickets else "")))
    if r.growth_28 <= cfg.decline_threshold and r.days_since_last_txn < cfg.inactive_days:
        h.append(("demand_decline", .50, f"earnings down {abs(r.growth_28):.0%} vs previous 28 days with no technical fault"))
    if r.services_used <= 2 and r.earn_vs_peer < .8 and r.lifetime_txns > 0 and r.days_since_last_txn < cfg.inactive_days:
        h.append(("narrow_service_mix", .70, f"offers only {int(r.services_used)} service(s); earns {r.earn_vs_peer:.0%} of tier median"))
    return h


def diagnose(r, cfg, facts: dict | None = None, llm=None, context_card: str | None = None) -> Diagnosis:
    pid = r.name
    hyps = rule_hypotheses(r, cfg)
    # failures explain decline better than "demand decline": drop it if a technical cause fired
    if any(c in ("low_liquidity", "device_issue") for c, _, _ in hyps):
        hyps = [x for x in hyps if x[0] != "demand_decline"]
    facts = facts or {}
    learned = facts.get("revealed_cause")
    if learned and learned in CAUSES and learned != "healthy":
        ev = [f"partner/field officer reported: {learned} (day {facts.get('revealed_day')})"]
        return Diagnosis(pid, learned, .95, ev + [e for _, _, e in hyps], {c: s for c, s, _ in hyps}, "memory")
    if not hyps:
        return Diagnosis(pid, "healthy", .8, ["no risk signals"], {}, "rules")
    hyps.sort(key=lambda x: -x[1])
    top = hyps[0]
    # human-only signals always win regardless of score order
    for c, s, e in hyps:
        if c in ("fraud_risk", "grievance"):
            top = (c, s, e)
            break
    d = Diagnosis(pid, top[0], top[1], [e for _, _, e in hyps], {c: s for c, s, _ in hyps if c != top[0]}, "rules")
    # an unanswered survey means asking again is pointless: act on the best guess
    if d.confidence < cfg.min_confidence_to_act and facts.get("survey_unanswered"):
        d.confidence = cfg.min_confidence_to_act
        d.evidence.append("diagnostic survey unanswered for 7+ days: acting on best hypothesis")
    # optional LLM adjudication for ambiguous cases
    ambiguous = d.confidence < cfg.min_confidence_to_act or (len(hyps) > 1 and hyps[0][1] - hyps[1][1] < .1)
    if llm is not None and ambiguous and d.cause not in ("fraud_risk", "grievance"):
        out = llm.adjudicate(context_card or "", [c for c, _, _ in hyps])
        if out:
            d = Diagnosis(pid, out["cause"], float(out["confidence"]), d.evidence + [f"LLM: {out['rationale']}"],
                          d.alternatives, "llm")
    return d
