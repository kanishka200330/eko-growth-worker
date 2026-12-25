# Individual contribution, learnings, what did not work, what I would improve

> **Kanishka: this is a draft. Edit every `[EDIT]` part so it describes exactly what you did. Mr. Sinha
> explicitly asked about individual contribution and allowed AI-assisted development, so be specific and honest
> about where AI helped. That honesty is part of what is being evaluated.**

## How this was built
I built this prototype between 25 and 28 December 2026 using an AI coding agent (Claude), as the brief allowed.
[EDIT: describe the split honestly, e.g. "The AI agent wrote most of the first version of the code from my
specifications; I designed the problem framing and evaluation approach, reviewed and ran every module,
investigated the results, made the fixes described below, and wrote/edited the documentation."]

### My contributions
- **Problem framing.** I translated Eko's objective ("month-on-month economic growth for every micro-entrepreneur")
  into one measurable outcome and a randomised control group to measure it. I also chose to start from my Olist
  work on retention, segmentation and service quality. [EDIT]
- **Domain model.** I defined the 8 causes of poor performance (wallet float, biometric device, service mix,
  demand decline, inactive, not activated, fraud risk, grievance) and the 11 interventions. [EDIT: say what you
  researched and what you changed]
- **Evaluation design.** Control group, difference-in-differences, ablations, chaos tests and release gates. [EDIT]
- **Debugging and analysis.** [EDIT: for each item, say whether you found it yourself or reviewed it]
  - found that memory from a previous run leaked into the next run (results changed between identical runs)
  - found that the worker was gaming its own success metric with commission boosters (details below)
  - found that fraud cases were re-entering the growth loop after the human review window closed
  - found that follow-ups were judged on incomplete data during a feed outage
- **Running and verifying.** I ran the demo, the evaluation suite and the tests on my laptop. [EDIT: confirm]
- **Documentation and demo video.** [EDIT]

## What I learnt
- **An agent is mostly harness, not model.** The decision logic is a small part of the work. Most of the effort
  went into guardrails, retries, memory, follow-ups and evaluation, which is the point of harness engineering.
- **Without a control group you fool yourself.** In one run the control group grew 6.3% on its own. A before/after
  comparison would have credited the worker with all of it.
- **Agents optimise what you measure, not what you mean.** The booster problem (below) is reward hacking in miniature.
- **Keep the model out of the critical path.** Rules plus validated, optional LLM calls gave a worker that is
  reproducible, cheap and safe even when the model returns garbage (tested with a fault-injecting provider).
- **Put policy outside the agent.** Making the gateway refuse unsigned actions (the NemoClaw/OpenShell idea) meant
  that whatever the planner or a model proposes, the rules are enforced in one place.
- [EDIT: add 1–2 things you personally found surprising]

## What did not work
1. **Metric gaming.** The first version judged a 14-day commission booster after 14 days by whether earnings rose.
   The booster raises earnings while it runs, so the worker learned that it "fixed" a narrow service mix: 42% observed
   success against a true 10%. The learning version did *worse* than a fixed playbook (10.6 vs 13.0 pts uplift).
   Fixed by judging 7 days after the booster ends, and by tying success to the cause (a new service actually in use).
2. **Learning is slow at small scale.** Even after the fix, learning beats the fixed playbook in only 4 of 5 seeds.
   With ~2 follow-ups per action per month, 12 weeks is not enough data.
3. **Too many human escalations.** "3 failures in a row → RM visit" produces about 7 escalations per week per 480
   partners. That is fine in a simulation, but it may be too much for a real field team.
4. **Diagnosis of demand decline is weak.** Random dips in healthy partners look like decline (most of the 26%
   diagnosis errors). The survey-first rule limits the damage but costs a week.
5. **Not built on OpenClaw / Hermes / NemoClaw.** I studied them but chose a small standalone Python harness so the
   whole loop is reproducible offline in seconds and every part can be explained. Porting is listed below.
6. **Real LLM providers not tested.** The Anthropic and OpenAI-compatible adapters are written but were not run
   against a live API (no key while building). Only the offline and chaos modes are tested.
7. **Marathi/Bengali messages** fall back to English templates unless an LLM is enabled.

## What I would improve next
1. **Pilot on real data in shadow mode** (the worker proposes, humans decide) to calibrate diagnosis and response rates.
2. **Better diagnosis:** a classifier trained on labelled outcomes (survey answers + field reports) instead of fixed thresholds; add seasonality (festivals, harvest, migration).
3. **Contextual learning:** learn which action works for which *type* of partner (tier, district, tenure), not just which cause.
4. **Run inside a real agent runtime:** package the loop as a Hermes Agent skill or run it as an OpenClaw agent inside NemoClaw/OpenShell, keeping my policy gate as an external policy; connect real WhatsApp Business / IVR APIs.
5. **Two-way conversations:** let an LLM handle partner replies beyond 1-tap answers, inside the same policy gate.
6. **Cost-aware planning:** optimise ₹ gain per ₹ spent and per human hour, not only expected gain.
7. **Monitoring in production:** dashboards for opt-out rate, escalation backlog, model fallback rate and drift in diagnosis accuracy.
