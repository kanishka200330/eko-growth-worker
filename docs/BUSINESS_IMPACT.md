# Assessment of potential business impact

## 1. What was measured (synthetic, 5 seeds)
| | Value |
|---|---|
| Extra earnings per managed partner, month 3 (difference-in-differences) | **₹234 / partner / month** (95% CI ₹202–266) |
| Relative uplift in partner earnings vs control | **+12.1 pts** (treatment +11.5%, control −0.7%) |
| Problem partners recovered | 76.6% vs 9.7% in control |
| Dormant partners reactivated | 90.3% vs 4.0% in control |
| Spend: incentives + field visits + device swaps (12 weeks, 480 partners) | ₹53,160 ≈ **₹40 / partner / month** |
| Digital contacts / field visits (12 weeks) | ~441 / ~94 |
| Human escalations (demo run, 12 weeks) | 86 RM follow-ups, 20 approvals, 11 fraud reviews, 11 grievances, 3 unreachable |

**Why the uplift is credible within the simulation:** it is measured against a randomised control group in the same
market, across 5 independent worlds, and it survives ablation (random actions do worse in every seed).

**Why it is not a forecast:** partner behaviour, response rates, commission rates and costs are assumptions I wrote
(`world.py`, `config.py`). The month-3 uplift also depends on the simulator's recovery speed. A real pilot is
needed to measure real response rates.

## 2. Unit economics (from the simulation)
- Partner-side return: ₹234 extra earnings for ₹40 spent per partner per month → roughly **6× in month 3**.
- Marginal value of intelligence: random actions cost ₹26 / partner / month and gave ₹175. The full worker's
  *extra* ₹59 costs ₹14 more → about **4× marginal return**. Much of the value comes simply from **acting on
  inactive and declining partners at all**. Diagnosis and learning add on top of that.
- Cost assumptions: field visit ₹300, device swap ₹1,500, booster ₹200, digital messages ₹0
  (real WhatsApp/IVR costs would add a little).

## 3. Illustrative scaling (formula, not a forecast)
```
extra partner income / month  = managed partners × uplift per partner
programme cost / month         = managed partners × cost per partner + human team time
company benefit / month        = extra partner income × (company revenue share of partner activity)
                                 + retained partners × (value of not re-acquiring them)
```
With the simulation's numbers, **10,000 managed partners × ₹234 ≈ ₹23.4 lakh extra partner income per month**,
for about ₹4 lakh of incentives and visits. The company's own revenue gain depends on its share of each transaction's
economics, which I don't know, so I leave it as a parameter.

## 4. Benefits that the number above does not capture
- **Risk:** fraud-like patterns go to the risk team within the first weekly cycle; the worker never "grows" them.
- **Service quality:** failure reasons (low float, biometric devices) are found from data before the partner gives up.
  That links directly to the Olist finding that delivery problems drove 1–2-star reviews.
- **Team leverage:** the worker handles the routine 80% (nudges, troubleshooting, follow-ups). People get a
  prioritised queue with a case card that says *why* the case is escalated.
- **Learning asset:** every intervention is a labelled experiment (cause, action, outcome) that improves the playbook.

## 5. Risks and what would need to be true
| Risk | Mitigation in the design | Still needed |
|---|---|---|
| Real response rates much lower | Learning shifts effort to what works; budgets cap spend | Pilot with a control group |
| Message fatigue / annoyance | 2 messages/week cap, 14-day cool-down, STOP honoured | Monitor opt-out rate |
| Human team overload (≈7 RM escalations/week per 480 partners) | Escalations only after 3 failures | Tune threshold; RM capacity planning |
| Incentive abuse | Approval above ₹500, weekly budget, judged after the booster ends | Abuse detection on boosters |
| Wrong diagnosis | Ask before acting when unsure; diagnosis judged against outcomes | Labelled real cases to calibrate |
| Data/privacy | Case cards exclude names, phone numbers, Aadhaar, bank details | Consent records, DPDP Act compliance review |

## 6. Proposed pilot to measure real impact
1. Pick 1–2 districts with roughly 1,000 partners; randomise 50% to the worker and 50% to business as usual.
2. Weeks 1–2: **shadow mode**. The worker proposes, humans decide, and the worker's proposals are compared with what humans did.
3. Weeks 3–10: autonomous for digital actions; human approval for incentives and field visits.
4. Primary metric: share of partners with month-on-month earnings growth. Secondary: reactivation, failure rates, opt-outs, cost per partner.
5. Decision rule written down in advance (for example: continue if uplift > 0 at 95% confidence and opt-outs < 2%).
