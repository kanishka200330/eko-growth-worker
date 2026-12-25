# Architecture

![Architecture](architecture.png)
(Source: `architecture.dot`; regenerate with `dot -Tpng architecture.dot -o architecture.png`)

```mermaid
flowchart TB
  subgraph Data["Data (synthetic stand-ins)"]
    T[Transactions<br/>by service, failure reason]
    C[Support tickets]
    P[Partner profiles]
    I[Partner replies]
  end
  subgraph Worker["AI Growth Worker — weekly heartbeat"]
    M[1 Monitor<br/>KPIs per partner] --> H[Health check<br/>data freshness]
    H --> D[2 Diagnose<br/>rules + evidence + learnt facts<br/>optional LLM]
    D --> PL[3 Plan<br/>skills + Thompson sampling]
    PL --> PR[Prioritise<br/>expected ₹ gain]
    E[5 Evaluate & adapt<br/>follow-up 14–21 days] --> PL
  end
  T & C & P --> M
  I --> D
  PR --> G{Policy gate<br/>outside the agent}
  G -- ALLOW + signed token --> GW[4 Channel gateway<br/>retry · circuit breaker · fallback]
  G -- ESCALATE --> HU[Humans<br/>risk · support · supervisor · RM · ops]
  D -- fraud / grievance --> HU
  GW --> PA((Partners))
  PA -.-> T
  PA -.-> I
  GW --> MEM[(Memory SQLite<br/>+ trace.jsonl)]
  HU -.-> MEM
  MEM --> E
```

## The weekly cycle (`worker.py: GrowthWorker.run_cycle`)
| Step | What happens | Output |
|---|---|---|
| 0. Observe | Read transactions up to yesterday, profiles and tickets (never hidden state) | raw arrays |
| 1. Monitor | 33 columns per partner: earnings, growth, activity, failure shares, service mix, fraud signals, peer gap, status | feature table |
| Health check | Share of partners with fresh data; below 90% → pause outreach, defer follow-ups, ops alert | `data_fresh` flag |
| Read replies | STOP → opt-out fact; survey digit → `revealed_cause` fact | facts |
| Evaluate follow-ups | For each action due: did the *cause-specific* metric move? → success/failure stored | learning signal |
| 2. Diagnose | Evidence scoring, learnt facts override rules, unsure → survey, optional LLM adjudication | cause + confidence + evidence |
| 3. Plan | Human-only causes → escalate. Otherwise choose an action by Thompson sampling, then build the plan (steps, target, follow-up) | proposals |
| Prioritise | Expected gain = gap to tier median × P(success) × 3 months − cost | ordered queue |
| Policy gate | Consent, message cap, cool-down, capacity, budget, content safety, approvals, repeated failures | ALLOW / DENY / ESCALATE |
| 4. Act | Gateway verifies the token and delivers with retries, circuit breaker and fallback | delivery result |
| Report | Portfolio KPIs (treatment and control), counts, gateway and LLM stats | weekly report + trace |

## Data the worker uses
| Source (real-world equivalent) | Fields | Used for |
|---|---|---|
| Transaction warehouse | daily successful/failed transactions per service, failure reason, money-transfer value, night-time count | earnings, failures, service mix, fraud signals |
| Partner master (CRM) | tier, district, state, language, onboarding date | peer benchmarks, language, activation |
| Support tickets | category, status | grievances, device complaints |
| Messaging inbox | replies | opt-outs, survey answers |
| Field reports | observed cause | learnt facts |

## Memory (`memory.py`, SQLite)
| Table | Purpose |
|---|---|
| `interventions` | each action: cause, confidence, plan (JSON), baseline metrics, follow-up day, outcome; idempotency key |
| `messages` | every contact attempt → frequency caps, audit |
| `escalations` | type, priority, reason, case card, status |
| `facts` | per-partner learnt facts: opted_out, revealed_cause, bad_channel, survey_unanswered |
| `trace` | append-only log of every event (also `trace.jsonl`) |

## Tools the agent can use
| Tool | Real-world equivalent | Guard |
|---|---|---|
| `world.observe()` | data warehouse query | health check |
| `world.tickets_until()` | CRM API | – |
| `world.send()` via `Gateway.deliver()` | WhatsApp Business API, SMS gateway, IVR, field-force app | policy token, retries, breaker |
| `world.human_review()` | ticket to risk/support team | only for human-only causes |
| `world.read_inbox()` | webhook from messaging provider | – |
| `LLMClient` | model API | validation + fallback |

## Why these design choices
- **Weekly cycle:** partner earnings are noisy day to day; weekly is frequent enough to catch problems early without over-messaging.
- **Rules first, LLM optional:** reproducible, cheap, testable; the model is used only where language or ambiguity needs it.
- **Policy outside the agent:** a single enforcement point the planner cannot bypass.
- **Judge by data, not by replies:** a partner saying "OK" is not success; a metric moving is.
- **Control group always on:** the worker's value is always measurable, even in production.
