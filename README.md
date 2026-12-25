# Autonomous Micro-Entrepreneur Growth Worker

An AI worker that **owns one business outcome — month-on-month earnings growth for a portfolio of
micro-entrepreneurs (retail payment partners)** — and runs the whole loop on its own:

**monitor → diagnose → plan → act → follow up → learn → escalate to humans when it should.**

Built as the assignment for the Eko evaluation pathway. It extends my
[Olist Sales & Customer Retention Analytics](https://github.com/kanishka200330/olist-ecommerce-analytics)
project: there I *analysed* retention, segmentation and the effect of service quality; here an agent
*acts* on the same kinds of signals and is measured on the result.

> **All data is synthetic.** Partners, transactions, commission rates, budgets and the way partners
> respond to interventions are simulated. The results show that the worker's logic works inside that
> simulation; they are not a forecast of real-world impact. See [Business impact](docs/BUSINESS_IMPACT.md).

![Architecture](docs/architecture.png)

---

## Results (5 random seeds, 600 partners, 12 weeks live, 20% randomised control group)

| | AI worker (treatment) | Control (untouched) |
|---|---|---|
| Change in avg partner earnings (last 4 weeks vs 4 weeks before go-live) | **+11.5%** | −0.7% |
| Uplift vs control | **+12.1 ± 2.1 pts** | |
| Extra earnings per partner per month (difference-in-differences) | **₹234 ± 37** (95% CI ₹202–266) | |
| Partners with a problem at start who recovered | **76.6%** | 9.7% |
| Dormant partners reactivated | **90.3%** | 4.0% |
| Partners with month-on-month growth | **52.4%** | 40.6% |
| Fraud-risk / grievance partners handed to humans | **100%** (98% of those escalations correct) | – |
| Guardrail violations (message cap, messaging after opt-out, growth actions on fraud cases) | **0** | – |

**Ablations (does each part matter?)** Mean uplift: full worker **12.1 pts** · fixed expert playbook (no learning)
10.4 pts · random actions (no diagnosis) 9.2 pts. The full worker beat random actions in **5/5** seeds
and the fixed playbook in **4/5**.

**Failure injection.** WhatsApp outage, 30% flaky channel APIs, an incomplete data feed and a deliberately
broken LLM: every scenario completed, still beat control, and had zero guardrail violations.

Full evidence: [docs/EVALUATION_AND_EVIDENCE.md](docs/EVALUATION_AND_EVIDENCE.md) ·
failure handling: [docs/FAILURE_HANDLING.md](docs/FAILURE_HANDLING.md) · raw outputs: `evals/results/`, `runs/`.

---

## What the worker does (mapped to the brief)

| Brief | How it is done | Code |
|---|---|---|
| Monitor business performance and earnings | Weekly heartbeat computes ~25 features per partner: earnings (7/28/30 days), MoM growth, active days, failure reasons, service mix, peer benchmark, fraud signals, open tickets | `monitor.py` |
| Identify inactive and underperforming entrepreneurs | Status per partner: never activated / inactive / declining / underperforming vs tier median / stable / growing | `monitor.py` |
| Understand possible reasons | Evidence-based diagnosis of 8 causes (low wallet float, device failure, narrow service mix, demand decline, inactive, not activated, fraud risk, grievance). If unsure, it **asks the partner** with a 1-tap WhatsApp survey; field-officer reports also feed back in | `diagnose.py` |
| Identify growth opportunities and personalised action plans | Skill library of 11 interventions; the plan has steps, a measurable target (e.g. "weekly earnings ₹260 → ₹389") and a follow-up date; messages in Hinglish/English | `skills.py`, `messaging.py` |
| Initiate interventions and follow-ups | Prioritises by expected ₹ gain under weekly capacity (150 contacts, 12 field visits, ₹8,000 incentives) and acts through a channel gateway | `worker.py`, `gateway.py` |
| Monitor effectiveness and adapt | Every action is judged from data after 14–21 days; outcomes update a Beta distribution per (cause, action); Thompson sampling shifts effort to what works | `worker.py`, `skills.py` |
| Escalate when humans are needed | Fraud signals → risk team; complaints → support; costly actions → supervisor approval; 3 failures in a row → relationship manager; broken data feed → ops | `policy.py`, `worker.py` |

## Engineering concepts from the brief

| Concept | In this project |
|---|---|
| **Context engineering** | A compact, fixed-format *case card* per partner (~10 numbers instead of hundreds of transaction rows, no personal data, hard character budget, least-important sections dropped first). The same card goes to an LLM or to a human in an escalation. (`context.py`) |
| **Harness engineering** | The loop, tools and guardrails around the reasoning: a **policy gate outside the agent** that signs every allowed action, a gateway that refuses unsigned actions, retries/backoff, circuit breakers, channel fallback, idempotency keys, durable SQLite memory and a JSONL trace of every decision. (`policy.py`, `gateway.py`, `memory.py`) |
| **Inference engineering** | The worker runs **without** a model by default (cheap, deterministic, reproducible). A model is used only where it adds value (ambiguous diagnoses, message personalisation), behind timeout → retry → JSON validation against an allow-list → fallback, with response caching and token accounting. Providers: Anthropic, any OpenAI-compatible endpoint (OpenAI, OpenRouter, Ollama, vLLM, NVIDIA NIM), or `chaos` for fault injection. (`llm.py`) |
| **Evaluation engineering** | A randomised control group inside the simulator, multi-seed runs, ablations, failure injection, a learning check against hidden ground truth, a safety audit computed from the *world's* log (not the worker's own claims), release gates and 24 unit/scenario tests. (`evals.py`, `tests/`) |

### How it relates to OpenClaw, NanoClaw, NemoClaw and Hermes Agent
I studied these frameworks and borrowed their ideas, but did **not** build on them for this 3-day prototype
(reasons in the [contribution note](docs/CONTRIBUTION_NOTE.md)):
- **OpenClaw**: a messaging gateway that connects an always-on agent to channels → my `Gateway` with the WhatsApp → SMS → IVR chain, plus the weekly heartbeat.
- **NanoClaw**: a small, auditable core with strict isolation → a small codebase (~2,300 lines of Python, standard library + pandas/numpy/matplotlib), and the agent can only reach the world through one gateway.
- **NVIDIA NemoClaw / OpenShell**: policy enforced *from outside* the agent → the `PolicyGate` signs actions and the gateway verifies the signature, so a buggy planner or a bad model output cannot bypass the rules.
- **Hermes Agent**: a skills-and-memory learning loop → a skill library whose success rates are learnt from measured outcomes.

---

## Quick start (about 5 minutes)

```bash
git clone https://github.com/kanishka200330/eko-growth-worker.git
cd eko-growth-worker
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

python -m growth_worker demo                  # full 12-week run (~5 s) + HTML report in runs/demo/
python -m growth_worker explain P0134         # the worker's case file for one partner
python -m growth_worker demo --chaos outage --out runs/outage     # WhatsApp outage injected
python -m growth_worker demo --llm chaos --chaos stale --out runs/broken   # broken LLM + incomplete data
python -m growth_worker eval                  # full evaluation suite (~1 min) -> evals/results/
pytest -q                                     # 24 tests
```
Open `runs/demo/report.html` in a browser. Add `--pause 1.5` to `demo` for a slower run when screen-recording.

**Optional: use a real LLM.** Set `ANTHROPIC_API_KEY` (and optionally `GW_LLM_MODEL`), then
`python -m growth_worker demo --llm anthropic`. For OpenAI-compatible servers set `GW_LLM_BASE_URL`,
`GW_LLM_API_KEY` and `GW_LLM_MODEL`, then use `--llm openai_compatible` (for example Ollama:
`GW_LLM_BASE_URL=http://localhost:11434/v1`). *The published results use the offline mode. The real-provider
adapters are written but were not tested against a live API, because no key was available while building.*

## Project structure
```
eko-growth-worker/
├── growth_worker/
│   ├── config.py      settings and assumptions (capacities, budgets, thresholds)
│   ├── world.py       synthetic partners + simulator (the "outside world"; hidden ground truth)
│   ├── monitor.py     MONITOR: per-partner features and portfolio KPIs
│   ├── diagnose.py    DIAGNOSE: evidence-based causes, learnt facts, optional LLM adjudication
│   ├── skills.py      PLAN: intervention library, expert priors, Thompson sampling, action plans
│   ├── messaging.py   message templates (Hinglish/English) and content-safety checker
│   ├── policy.py      POLICY GATE: guardrails the agent cannot override; signs allowed actions
│   ├── gateway.py     ACT: channel delivery with retries, circuit breaker, fallback, dead letters
│   ├── memory.py      MEMORY: SQLite case files, outcomes, escalations, trace log
│   ├── context.py     context engineering: compact case cards
│   ├── llm.py         inference harness: offline / Anthropic / OpenAI-compatible / chaos
│   ├── worker.py      the weekly autonomous cycle
│   ├── simulate.py    randomised experiment runner + outcome and safety metrics
│   ├── evals.py       evaluation suites and release gates
│   ├── report.py      CSV exports + HTML run report
│   └── __main__.py    command line (demo / explain / eval)
├── tests/             24 unit and scenario tests
├── runs/              evidence: 3 complete runs (report.html, trace.jsonl, SQLite memory, CSVs, console output)
├── evals/results/     evidence: multi-seed, ablation, chaos and learning results + release gates
└── docs/              architecture, evidence, failure handling, business impact, contribution note,
                       demo script, code walkthrough
```

## Limitations (read before quoting any number)
- **Synthetic world.** How partners respond is written by me in `world.py` (`TRUE_EFFECT`). The worker never reads it, but the results depend on it. Real response rates must come from a pilot.
- **Rule-based diagnosis.** Diagnosis is 74% accurate overall and 82% when the worker is confident enough to act. Most errors are healthy partners whose earnings dipped from random noise; for those the worker asks before acting.
- **Human load.** About 7 relationship-manager escalations per week for 480 partners in the demo run (86 in 12 weeks) ("3 failed interventions in a row"). At scale this needs tuning or more automation.
- **Learning is slow at this scale.** Over 12 weeks, learning beat the fixed playbook in only 4 of 5 seeds.
- **Real LLM providers untested** (see above). The chaos provider tests the harness, not model quality.

## Licence and data
Code: MIT. Data: fully synthetic (generated by `world.py`); names are random combinations, phone numbers are masked placeholders.

**Author:** Kanishka Dixit · B.Tech CSE, BIT Mesra (2026) · kanishkadixit763@gmail.com · [GitHub](https://github.com/kanishka200330)
