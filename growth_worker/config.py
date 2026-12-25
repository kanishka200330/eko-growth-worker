"""
All tunable settings in one place.

Numbers here are ASSUMPTIONS for a synthetic prototype (commission rates, budgets,
capacities). They are not Eko's real figures. Change them to see how the worker behaves.
"""
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Services a micro-entrepreneur (retail partner) offers, and the commission
# the partner earns per successful transaction (synthetic assumption, in ₹).
# ---------------------------------------------------------------------------
SERVICES = ["aeps_cash_withdrawal", "money_transfer", "bill_payment", "recharge", "loan_collection"]
COMMISSION_PER_TXN = [5.0, 10.0, 2.0, 1.5, 6.0]
# Services that need the partner's prepaid wallet ("float"). Low float -> these fail.
FLOAT_SERVICES = [False, True, True, True, True]

FAILURE_REASONS = ["insufficient_balance", "biometric_fail", "bank_or_network", "other"]

# Hidden "true causes" used by the simulator. The agent never sees these directly.
CAUSES = [
    "healthy",             # doing fine
    "low_liquidity",       # wallet float runs out -> failed transactions
    "device_issue",        # biometric scanner failing -> failed AePS withdrawals
    "narrow_service_mix",  # only offers 1-2 services, earns below peers
    "demand_decline",      # losing customers (competition etc.), no technical fault
    "inactive",            # used to transact, has stopped
    "not_activated",       # onboarded but never transacted
    "fraud_risk",          # suspicious pattern -> humans must review, never "grow" it
    "grievance",           # has an unresolved complaint -> humans must handle
]
HUMAN_ONLY_CAUSES = {"fraud_risk", "grievance"}


@dataclass
class WorldConfig:
    n_partners: int = 600
    baseline_weeks: int = 26          # history before the worker starts
    agent_weeks: int = 12             # weeks the worker is live
    control_share: float = 0.20       # random hold-out that the worker never touches
    seed: int = 7
    start_date: str = "2026-06-29"    # synthetic calendar (a Monday)
    # hazard of a NEW problem appearing per partner per week during the live period
    new_problem_weekly_hazard: float = 0.006
    # chaos settings (failure injection)
    channel_transient_error_rate: float = 0.05
    whatsapp_outage_weeks: tuple = ()   # e.g. (3,) -> WhatsApp API down during live week 3
    data_delay_weeks: tuple = ()        # weeks when the data feed arrives incomplete


@dataclass
class WorkerConfig:
    # ---- capacity per weekly cycle (what a real team could afford) ----
    max_digital_contacts_per_week: int = 150
    max_field_visits_per_week: int = 12
    incentive_budget_per_week: float = 8000.0       # ₹
    # ---- guardrails enforced by the policy gate ----
    max_messages_per_partner_per_week: int = 2
    cooldown_days_after_action: int = 14             # wait before judging / acting again
    max_attempts_before_escalation: int = 3
    incentive_needs_approval_above: float = 500.0    # ₹ per partner
    followup_days: int = 14
    # ---- detection thresholds ----
    inactive_days: int = 14
    failure_share_threshold: float = 0.15
    decline_threshold: float = -0.20                 # last 28d vs previous 28d
    min_confidence_to_act: float = 0.55              # below this -> ask the partner first
    data_freshness_min_coverage: float = 0.90        # share of partners with fresh data
    # ---- learning ----
    use_learning: bool = True     # Thompson sampling over (cause, action) outcomes
    use_diagnosis: bool = True    # False = ablation: pick random actions
    llm_provider: str = "offline"  # offline | anthropic | openai_compatible | chaos
