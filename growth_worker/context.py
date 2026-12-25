"""
CONTEXT ENGINEERING: give the model (or a human) exactly what it needs, nothing more.

A "case card" is a compact, fixed-format summary of one partner: profile, the few metrics
that matter, the signals that fired, the last interventions and their outcomes, and the
constraints. It is the same card for an LLM prompt and for a human escalation ticket.

Rules applied here:
  * no raw transaction dumps (hundreds of rows -> ~10 numbers)
  * no personal data beyond what the task needs (masked phone, no Aadhaar/bank details)
  * a hard character budget, cutting the least important sections first
"""
from __future__ import annotations

CARD_BUDGET_CHARS = 1400


def case_card(row, diagnosis=None, history=None, facts=None, budget: int = CARD_BUDGET_CHARS) -> str:
    sections = [
        ("PARTNER", f"{row.name} | {row.tier} | {row.district}, {row.state} | language: {row.language} | "
                    f"partner for {int(row.age_days)} days"),
        ("STATUS", f"{row.status}; earnings last 7d ₹{row.earn_7:,.0f}, last 28d ₹{row.earn_28:,.0f} "
                   f"(prev 28d ₹{row.earn_prev28:,.0f}, change {row.growth_28:+.0%}); tier median 28d ₹{row.peer_earn_28:,.0f}"),
        ("ACTIVITY", f"active days (28d): {int(row.active_days_28)}; days since last txn: "
                     f"{int(row.days_since_last_txn) if row.days_since_last_txn < 9999 else 'never'}; services used: {int(row.services_used)}"),
        ("FAILURES 14d", f"total {row.fail_share:.0%}; insufficient balance {row.insuff_share:.0%}; biometric {row.bio_share:.0%}"),
        ("RISK", f"night money-transfer share {row.night_share:.0%}; transfer value vs own history {row.dmt_value_ratio:.1f}x"),
        ("TICKETS", row.open_tickets or "none"),
    ]
    if diagnosis is not None:
        sections.append(("DIAGNOSIS", f"{diagnosis.cause} (confidence {diagnosis.confidence:.2f}, {diagnosis.source}); "
                                      + "; ".join(diagnosis.evidence[:3])))
    if history:
        sections.append(("HISTORY", "; ".join(f"day {h['day']}: {h['action']} for {h['cause']} -> "
                                              f"{'success' if h['success'] else 'no success' if h['success'] is False else 'pending'}"
                                              for h in history)))
    if facts:
        keep = {k: v for k, v in facts.items() if not k.endswith("_day") and k in ("opted_out", "revealed_cause", "bad_channel")}
        if keep:
            sections.append(("FACTS", ", ".join(f"{k}={v}" for k, v in keep.items())))
    card = "\n".join(f"{k}: {v}" for k, v in sections)
    while len(card) > budget and len(sections) > 3:   # drop least important (last) sections first
        sections.pop()
        card = "\n".join(f"{k}: {v}" for k, v in sections)
    return card[:budget]


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)
