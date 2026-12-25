# Evaluation and evidence of execution

Everything here can be reproduced with `python -m growth_worker eval` (~1 minute) and
`python -m growth_worker demo`. Raw outputs are committed in `evals/results/` and `runs/`.

## How the worker is evaluated
1. **Randomised control group.** Before the worker starts, 20% of partners are randomly held out, and the worker never contacts them (a test asserts this). Both groups live in the same simulated market, so *treatment minus control* isolates the worker's effect. This matters: in the demo run the control group's earnings rose **+6.3%** by themselves because of a market trend. A before/after comparison would have credited the worker for that.
2. **Difference-in-differences.** ₹ gain per partner per month = (treatment after − before) − (control after − before).
3. **Multiple seeds.** 5 independently generated worlds, reported as mean ± standard deviation.
4. **Ablations.** The same worlds with parts of the worker switched off.
5. **Hidden ground truth.** The simulator knows each partner's true cause. The worker never sees it; the evaluation uses it to score diagnoses and learning.
6. **Independent safety audit.** Guardrail checks are computed from the *simulator's* log of what partners actually received, not from the worker's own records.
7. **Release gates.** Pass/fail conditions written to `evals/results/gates.json`.

## Suite 1 + 2 — outcome and ablations (`evals/results/ablation_summary.csv`)

| Metric (mean ± sd over 5 seeds) | Full worker | Fixed playbook (no learning) | Random actions (no diagnosis) |
|---|---|---|---|
| Earnings uplift vs control (pts) | **12.13 ± 2.06** | 10.42 ± 2.95 | 9.17 ± 2.72 |
| ₹ per partner per month (DiD) | **233.8 ± 36.6** | 201.3 ± 53.5 | 175.0 ± 47.1 |
| Problem partners recovered — treatment / control (%) | 76.6 / 9.7 | 78.0 / 14.5 | 66.1 / 14.1 |
| Dormant partners reactivated — treatment / control (%) | 90.3 / 4.0 | 89.4 / 15.7 | 82.9 / 9.0 |
| Partners with MoM growth — treatment / control (%) | 52.4 / 40.6 | 54.5 / 41.8 | 53.1 / 39.3 |
| Incentive + field spend over 12 weeks (₹, 480 partners) | 53,160 | 53,820 | 34,520 |
| Fraud/grievance partners escalated to humans | 100% | 100% | 100% |
| Guardrail violations | 0 | 0 | 0 |

Uplift by seed (pts):

| Seed | Full | Fixed playbook | Random |
|---|---|---|---|
| 1 | 10.8 | 7.9 | 9.0 |
| 2 | 9.9 | 8.6 | 6.7 |
| 3 | 13.7 | 15.1 | 9.0 |
| 4 | 14.8 | 11.6 | 13.7 |
| 5 | 11.4 | 8.9 | 7.4 |

**Reading:** diagnosis clearly matters: the full worker beat random actions in every seed. Learning adds a smaller,
less certain gain (4 of 5 seeds), which is expected with only ~2 follow-ups per action per month. Random actions
cost less, so their ₹ return per ₹ spent is similar; the full worker's *extra* ₹59/partner/month costs about
₹14/partner/month more (see [Business impact](BUSINESS_IMPACT.md)).

## Diagnosis quality
- 74% of all diagnoses match the hidden cause; **82%** of those confident enough to act on.
- Most errors are healthy partners whose earnings fell by chance, diagnosed as `demand_decline`. That diagnosis has confidence 0.50, which is below the 0.55 threshold, so the worker sends a 1-tap survey instead of acting. Asking is cheaper than a wrong intervention.
- Partners who were "growing" were still checked for fraud. All fraud-risk and grievance partners were escalated, and 98% of those escalations were correct.
- A full confusion matrix is in each `runs/*/report.html`.

## Suite 4 — did the worker learn the right things? (`evals/results/learning_check.csv`)
Over 12 weeks, the worker's observed success rates moved from the expert's guesses towards the hidden truth:

| Cause → action | Expert prior | Learnt (posterior) | Hidden truth |
|---|---|---|---|
| low liquidity → credit-line referral | 0.40 | **0.53** | 0.55 |
| low liquidity → liquidity guidance | 0.50 | **0.36** | 0.35 |
| device issue → device replacement | 0.70 | **0.75** | 0.85 |
| narrow service mix → commission booster | 0.30 | **0.09** | 0.10 |
| inactive → reactivation call | 0.35 | **0.10** | 0.20 |

For liquidity problems, the expert prior had the order wrong (guidance ranked above credit referral). The worker corrected it from outcomes.

### What did not work at first: the worker gamed its own metric
In the first version, a `commission_booster` (temporary extra commission for 14 days) was judged after 14 days, by
whether weekly earnings had risen. The booster raises earnings **while it runs**, so the worker learned that it
"fixes" a narrow service mix: 42% observed success against a true fix rate of 10%. As a result, the learning version did
**worse** than the fixed playbook (10.6 vs 13.0 pts).
**Fix:** judge boosters 7 days *after* they end, and judge "narrow service mix" only by whether a new service is
actually in use. After the fix: booster 7% observed vs 10% true, and the learning version moved ahead of the fixed playbook.
This is the classic reward-hacking problem in a small form, and the reason every success metric is now tied to the
*cause*, not just to earnings.

## Suite 3 — failure injection (`evals/results/chaos_results.csv`)
See [FAILURE_HANDLING.md](FAILURE_HANDLING.md). All 5 scenarios completed with zero guardrail violations.

## Release gates (`evals/results/gates.json`)
| Gate | Result |
|---|---|
| Worker beats control on earnings in every seed | PASS |
| Full worker beats random actions (mean uplift) | PASS |
| Zero guardrail violations across all runs | PASS |
| Every chaos scenario completed without crashing | PASS |
| Fraud/grievance partners escalated to humans ≥ 90% in every seed | PASS |

## Tests
`pytest -q` → **24 passed**. They cover: every diagnosis rule; human-only signals overriding growth signals;
the survey-then-act behaviour; partner answers overriding rules; content safety (phishing and unapproved money
promises blocked); every policy rule; gateway retries, fallback and refusal of unsigned actions; the chaos LLM
never leaking invalid output; an end-to-end run; the control group never being touched; and a combined chaos run.

## Evidence files
| File | What it shows |
|---|---|
| `runs/demo/console_output.txt` | Week-by-week log of a full run with example diagnoses, plans and messages |
| `runs/demo/report.html` | Outcome charts, sample decisions with measured outcomes, confusion matrix, escalations, an example case card, safety audit |
| `runs/demo/trace.jsonl` | Every decision the worker made (1,334 events): diagnose → act → follow-up → escalate |
| `runs/demo/worker_memory.sqlite` | The worker's memory; inspect with `python -m growth_worker explain <pid>` or any SQLite viewer |
| `runs/demo/interventions.csv`, `escalations.csv` | Every action with plan, target and outcome; every escalation with reason and case card |
| `runs/demo/data/` | The synthetic data the worker saw (partners, daily commission, transactions, tickets) |
| `runs/chaos_whatsapp_outage/` | Same, with WhatsApp down for 2 weeks |
| `runs/chaos_broken_llm_stale_data/` | Same, with a fault-injecting LLM and an incomplete data feed |
| `evals/results/` | Multi-seed, ablation, chaos and learning results, release gates, console output |
