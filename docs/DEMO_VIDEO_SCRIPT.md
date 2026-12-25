# Demo video script (3–4 minutes)

**Setup:** screen recorder (OBS Studio, free, or Windows `Win + Alt + R` / Xbox Game Bar), terminal font size 16+,
browser with `runs/demo/report.html` ready. Record at 1080p. Speak slowly; it's fine to pause and cut later.

| Time | Show on screen | Say (in your own words) |
|---|---|---|
| 0:00–0:20 | README top + architecture diagram | "Hi, I'm Kanishka. This is an autonomous AI worker that owns one outcome: month-on-month earnings growth for a portfolio of micro-entrepreneurs. It monitors, diagnoses, plans, acts, follows up, learns and escalates to humans. All data is synthetic." |
| 0:20–0:45 | Architecture diagram, point to each box | "Every week it computes KPIs per partner, diagnoses why someone is declining, picks an intervention, and passes every action through a policy gate that sits outside the agent. Only signed actions can go out through the channel gateway. Outcomes are measured after two to three weeks and fed back into learning." |
| 0:45–1:45 | Terminal: `python -m growth_worker demo --pause 1.5` | Narrate as it runs: "Week 1, it found 22 inactive and 28 declining partners… here it diagnosed low wallet balance from 34% failed transactions and referred the partner to a float credit line. WhatsApp failed for this partner, so it fell back to SMS… these are fraud-risk and grievance cases going straight to humans… here follow-ups are coming back and it learns which actions worked." |
| 1:45–2:15 | Outcome block at the end of the run | "Against a randomised control group that it never touched: problem partners recovered 78% vs 19%, dormant partners reactivated 83% vs 17%, and zero guardrail violations." |
| 2:15–2:45 | `report.html`: earnings chart, sample decisions table | "Notice the control group also grew, from a market trend. That's why I measure against a control and not before vs after. Across 5 seeds, the uplift is 12 points, about ₹234 per partner per month in the simulation." |
| 2:45–3:15 | `python -m growth_worker demo --chaos outage --out runs/outage` (or show `runs/chaos_whatsapp_outage/console_output.txt`) | "Failure handling: here WhatsApp is down for two weeks. The circuit breaker trips and traffic moves to SMS and IVR. With a broken LLM, every bad output is rejected and the worker falls back to rules. With incomplete data it pauses outreach and alerts ops." |
| 3:15–3:35 | `python -m growth_worker explain P0134` | "Every decision is traceable: here is one partner's full case file: diagnosis, evidence, action, outcome." |
| 3:35–3:55 | `docs/EVALUATION_AND_EVIDENCE.md`, metric-gaming section | "Something that didn't work: the worker gamed its own metric with commission boosters. I fixed it by judging boosters after they end. The full evaluation, limitations and next steps are in the repo. Thank you." |

**Before recording:** run `python -m growth_worker demo` once, so you know where the interesting lines appear.
The numbers you say must match **your** run. The demo uses seed 7, so it should reproduce the numbers above,
but check your screen.

**Upload:** YouTube (Unlisted) or Google Drive (anyone with the link can view), and put the link at the top of the README.
