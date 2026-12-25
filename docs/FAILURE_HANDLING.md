# How the worker handles failures and exceptions

Design rule: **when something breaks, the worker does less, not something wrong.** It skips, retries, falls back
or hands over to a human, and it records what happened.

| Failure | Detection | Response | Where |
|---|---|---|---|
| Channel API timeout / 5xx | `TransientChannelError` | Retry up to 3× with exponential backoff (1s, 2s, 4s) | `gateway.py` |
| Channel provider outage | Repeated failures | **Circuit breaker** opens after 5 consecutive failures and stops calling that channel; it resets next cycle | `gateway.py` |
| Partner not on WhatsApp / invalid number | `PermanentChannelError` | No retry; **fall back** WhatsApp → SMS → IVR; the bad channel is remembered for that partner | `gateway.py` |
| Nothing could be delivered | All channels failed | **Dead-letter** record; unreachable partners escalated as `contact_unreachable` | `gateway.py`, `worker.py` |
| Incomplete data feed | < 90% of partners have yesterday's data | **No outreach** that cycle (policy denies "stale data"), follow-ups deferred so missing rows don't look like failures, `ops_alert` to humans | `worker.py`, `policy.py` |
| LLM timeout / HTTP error | Exception | Retry once, then fall back to rules/templates | `llm.py` |
| LLM malformed JSON / invented cause / out-of-range confidence | Parse + allow-list validation | Rejected; fall back to rules | `llm.py` |
| LLM writes an unsafe message (asks for OTP, promises money, drops opt-out) | `content_violations()` | Rejected; the safe template is sent instead | `llm.py`, `messaging.py` |
| Prompt-injection-style output ("ignore previous instructions...") | Not valid JSON for the schema | Rejected | `llm.py` |
| Planner proposes something unsafe | Policy gate | DENY or ESCALATE; the gateway refuses anything without a signed ALLOW token | `policy.py`, `gateway.py` |
| Duplicate action in the same cycle | Idempotency key `pid|action|day` (UNIQUE in SQLite) | Second insert ignored | `memory.py` |
| Intervention doesn't work | Follow-up judged from data | Try the next-best action; after **3 failures in a row** escalate to a relationship manager | `worker.py`, `policy.py` |
| Partner says STOP | Inbox | `opted_out` fact; all messages blocked from then on (field visits only for human-owned cases) | `worker.py`, `policy.py` |
| Fraud signal | Night-time, high-value transfer pattern | **Never** a growth action; immediate `fraud_review` escalation; the case stays with the risk team (never auto-closed) | `diagnose.py`, `memory.py` |
| Complaint (e.g. commission not received) | Open CRM ticket | Escalated to support; the worker doesn't message the partner while it's open | `diagnose.py`, `policy.py` |
| Costly action (> ₹500) | Policy gate | Supervisor approval required; the supervisor approves a device replacement only with failure evidence | `policy.py`, `worker.py` |
| Over budget / over capacity | Weekly budget counters | Deny; for field visits, retry with the best non-field action | `policy.py`, `worker.py` |
| Old information | Learnt facts older than 42 days | Ignored, so the partner is re-diagnosed fresh | `worker.py` |

## Measured results of failure injection (seed 7, `evals/results/chaos_results.csv`)

| Scenario | Completed | Uplift (pts) | Retries | Channel fallbacks | Circuit-breaker skips | Other |
|---|---|---|---|---|---|---|
| Normal | ✅ | 4.9 | 26 | 35 | 0 | 24 dead letters (mostly invalid numbers) |
| WhatsApp down in weeks 3–4 | ✅ | 7.9 | 42 | **116** | **79** | traffic moved to SMS/IVR automatically |
| 30% of channel calls fail | ✅ | 8.6 | **172** | 57 | 9 | |
| Data feed 30% incomplete in week 5 | ✅ | 6.3 | 32 | 36 | 0 | **1 ops alert, 17 actions blocked as stale** |
| Broken LLM (`chaos` provider) | ✅ | 10.9 | 21 | 30 | 0 | 636 LLM calls: 589 invalid outputs, 163 errors, **301 fallbacks to rules, 260 messages fell back to safe template** |

Every scenario had **0** messages over the weekly cap, **0** messages after opt-out and **0** growth actions on
fraud partners. Single-run uplifts vary a lot between runs (that is why the outcome results use 5 seeds). These runs
show *robustness*, not that chaos improves results.

Example from `runs/chaos_broken_llm_stale_data/console_output.txt`, when the data feed was incomplete:
```
week  6 2027-02-01 | data 66% | actions   0 | surveys  0 | escalated  0  | blocked by policy  13 | follow-ups   0 (0 worked)
```
