# Code walkthrough: read this before the interview

Read the files in this order. Each section says what the file does, the one idea to remember, and a likely question.

### 1. `config.py`: assumptions
All numbers you might be asked to change: services and commission per transaction, the 8 causes, capacity
(150 contacts, 12 field visits, ₹8,000 incentives per week), guardrails (2 messages/week, 14-day cool-down,
approval above ₹500, escalate after 3 failures) and thresholds.
**Q: Where did these numbers come from?** They're assumptions for a synthetic prototype, collected in one place so they can be replaced with real values.

### 2. `world.py`: the simulated reality
Generates 600 partners with a hidden true cause. Each day it simulates transactions with Poisson counts, failures by
reason and commission. `send()` decides whether an intervention works using `TRUE_EFFECT` (hidden from the worker).
It also raises realistic errors: invalid number, not on WhatsApp, timeouts, outages.
**Idea:** the worker and the world talk only through API-like methods, the same way a real agent talks to real systems.
**Q: Isn't it circular that you wrote both?** Partly. That's why results are framed as "the logic works in simulation", the true effects are deliberately different from the worker's priors, and a real pilot is proposed.

### 3. `monitor.py`: features
Turns arrays into one row per partner: `earn_7/28/30`, `growth_28`, `mom_growth`, `days_since_last_txn`, failure
shares (14-day and 7-day), `services_used`, `earn_vs_peer` (vs tier median), fraud signals (`night_share`,
`dmt_avg_value`) and `status`.
**Idea:** this is RFM-style thinking from the Olist project (recency = days since last transaction, monetary = earnings), plus operational signals.

### 4. `diagnose.py`: why is this partner struggling?
`rule_hypotheses()` turns signals into (cause, score, evidence). Human-only signals (fraud, grievance) always win.
A fact the partner or a field officer reported overrides the rules. Confidence below 0.55 means "ask first" (survey).
An LLM is consulted only for ambiguous cases, and only to choose from the candidate list.
**Q: Why not let an LLM diagnose everything?** Cost, speed, reproducibility and testability. The rules are 82% accurate when confident; the LLM adds value only for ambiguous cases.

### 5. `skills.py`: what to do
`ACTIONS` lists 11 interventions (channel, cost). `PLAYBOOK` holds expert prior success rates per cause.
`SkillLibrary.choose()` uses **Thompson sampling**: for each action, sample from Beta(successes + prior, failures + prior) and pick the highest sample. It mostly picks the best action but keeps exploring.
`build_plan()` creates steps, a target and a follow-up date.
**Q: Explain Thompson sampling simply.** Each action has a belief about its success rate. Draw one random guess from each belief and use the action with the best guess. Actions with few trials have wide beliefs, so they sometimes win: that's exploration.

### 6. `messaging.py`: what to say
Hinglish/English templates filled with the partner's own numbers. `content_violations()` blocks credential
requests (OTP, PIN, Aadhaar number…), money promises without an approved incentive, a missing opt-out and long text.

### 7. `policy.py`: rules the agent can't break
`check()` returns ALLOW (with a signed token), DENY or ESCALATE. It is not part of the decision logic. The gateway
verifies the token, so nothing goes out without passing the gate.
**Q: What stops the agent from spamming a partner?** The message cap and cool-down in the policy gate. The safety audit, computed from the *simulator's* log, shows 0 violations in every run.

### 8. `gateway.py`: getting the message out
Retries with backoff, circuit breaker per channel, WhatsApp → SMS → IVR fallback, remembers permanent failures,
dead letters.

### 9. `memory.py`: durable state
SQLite tables for interventions, messages, escalations, facts and the trace. The idempotency key prevents
duplicate actions. `skill_counts()` feeds learning.

### 10. `context.py` and `llm.py`: context and inference engineering
The case card: compact, no personal data, character budget. `LLMClient._json_call()` is the harness:
cache → call → extract JSON → validate → retry once → fall back. The `chaos` provider injects bad outputs to prove the harness works.

### 11. `worker.py`: the loop
`run_cycle()` = health check → replies → follow-ups (`judge()` uses cause-specific success metrics) → diagnose →
plan → prioritise → `_act()` (policy → approval/escalation → gateway → memory).
**Q: How does it adapt?** Follow-up outcomes update the success counts, which change future Thompson sampling. Repeated failure on one partner leads to a different action, then a human.

### 12. `simulate.py` and `evals.py`: proving it works
`run()` = randomised split, baseline period, 12 weekly cycles. `outcomes()` computes treatment vs control,
difference-in-differences, recovery, reactivation and safety from ground truth. `evals.py` runs 5 seeds × 3 variants,
chaos scenarios, the learning check and release gates.

## Numbers to remember
- 600 partners, 26 weeks of history, 12 weeks live, 20% control.
- Uplift **+12.1 pts**, **₹234/partner/month**, recovery 77% vs 10%, reactivation 90% vs 4% (5-seed means).
- Diagnosis 74% overall, 82% when confident; 100% of fraud/grievance partners escalated.
- 0 guardrail violations; 24 tests; 5/5 release gates.
- Cost ≈ ₹40/partner/month in the simulation.
