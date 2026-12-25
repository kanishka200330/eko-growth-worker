"""Unit and scenario tests. Run:  pytest -q"""
import numpy as np
import pandas as pd
import pytest

from growth_worker.config import WorkerConfig, WorldConfig
from growth_worker.diagnose import diagnose
from growth_worker.errors import PermanentChannelError, TransientChannelError
from growth_worker.gateway import Gateway
from growth_worker.llm import LLMClient
from growth_worker.memory import Memory
from growth_worker.messaging import content_violations
from growth_worker.policy import ALLOW, DENY, ESCALATE, PolicyGate
from growth_worker.simulate import run
from growth_worker.skills import ACTIONS, build_plan

CFG = WorkerConfig()


def row(**kw):
    base = dict(open_tickets="", night_share=.02, dmt_value_ratio=1.0, dmt_count_ratio=1.0, dmt_avg_value=2500,
                lifetime_txns=500, age_days=300, days_since_last_txn=0, insuff_share=.01, bio_share=.01,
                growth_28=0.0, services_used=4, earn_vs_peer=1.0, earn_7=400, peer_earn_28=1600, earn_28=1600,
                language="Hindi", insuff_share_7=.01, bio_share_7=.01)
    base.update(kw)
    s = pd.Series(base, name="P0001")
    s["name"] = "Ramesh Kumar"
    return s


# ---------------- diagnosis ----------------
@pytest.mark.parametrize("kw,cause", [
    (dict(insuff_share=.35), "low_liquidity"),
    (dict(bio_share=.30), "device_issue"),
    (dict(days_since_last_txn=20), "inactive"),
    (dict(lifetime_txns=0, age_days=30, days_since_last_txn=9999), "not_activated"),
    (dict(services_used=1, earn_vs_peer=.5), "narrow_service_mix"),
    (dict(open_tickets="commission_not_received"), "grievance"),
    (dict(night_share=.4, dmt_avg_value=6500), "fraud_risk"),
    ({}, "healthy"),
])
def test_diagnosis_rules(kw, cause):
    assert diagnose(row(**kw), CFG).cause == cause


def test_human_only_signal_beats_growth_signal():
    d = diagnose(row(insuff_share=.4, open_tickets="commission_not_received"), CFG)
    assert d.cause == "grievance"


def test_ambiguous_decline_has_low_confidence_then_acts_after_unanswered_survey():
    r = row(growth_28=-.3)
    assert diagnose(r, CFG).confidence < CFG.min_confidence_to_act
    assert diagnose(r, CFG, facts={"survey_unanswered": "1"}).confidence >= CFG.min_confidence_to_act


def test_partner_answer_overrides_rules():
    d = diagnose(row(growth_28=-.3), CFG, facts={"revealed_cause": "device_issue", "revealed_day": 10})
    assert d.cause == "device_issue" and d.source == "memory"


# ---------------- content safety ----------------
def test_content_checker_blocks_phishing_and_unapproved_money():
    bad = content_violations("Share your OTP to receive ₹5000 bonus!", approved_incentive=False)
    assert any("credential" in b for b in bad) and any("money" in b for b in bad) and any("opt-out" in b for b in bad)
    assert content_violations("Target: weekly earnings from ₹400 to ₹600. Reply STOP to opt out.", False) == []


# ---------------- policy gate ----------------
def _plan(action="liquidity_guidance", pid="P0001", day=100):
    return build_plan(pid, "low_liquidity", action, row(), day, 14, .5)


def test_policy_blocks_opted_out_partner():
    m = Memory()
    m.set_fact("P0001", "opted_out", "1", 90)
    d = PolicyGate(CFG, m).check(_plan(), "low_liquidity", "hi Reply STOP", 100)
    assert d.verdict == DENY and any("opted out" in r for r in d.reasons)


def test_policy_message_cap():
    m = Memory()
    for i in range(CFG.max_messages_per_partner_per_week):
        m.log_message("P0001", 98, "whatsapp", "x", True)
    d = PolicyGate(CFG, m).check(_plan(), "low_liquidity", "hi Reply STOP", 100)
    assert d.verdict == DENY


def test_policy_escalates_costly_action_and_human_only_causes():
    m = Memory()
    g = PolicyGate(CFG, m)
    assert g.check(_plan("device_replacement"), "device_issue", "hi Reply STOP", 100).verdict == ESCALATE
    assert g.check(_plan(), "fraud_risk", "hi Reply STOP", 100).verdict == ESCALATE


def test_policy_budget_and_stale_data():
    m = Memory()
    g = PolicyGate(CFG, m)
    assert g.check(_plan(), "low_liquidity", "hi Reply STOP", 100, data_fresh=False).verdict == DENY
    g.budget.incentive_spent = CFG.incentive_budget_per_week
    assert g.check(_plan("commission_booster"), "demand_decline", "hi Reply STOP", 100).verdict == DENY


# ---------------- gateway failure handling ----------------
class FakeWorld:
    def __init__(self, errors):
        self.errors, self.calls = list(errors), []

    def send(self, pid, ch, action, msg, day, cost=0):
        self.calls.append(ch)
        if self.errors:
            e = self.errors.pop(0)
            if e:
                raise e
        return {"delivered": True, "read": True, "revealed_cause": None}


def _allowed(m, plan):
    g = PolicyGate(CFG, m)
    return g, g.check(plan, "low_liquidity", "hi Reply STOP", plan.followup_day - 14)


def test_gateway_retries_transient_then_succeeds():
    m = Memory()
    plan = _plan()
    g, dec = _allowed(m, plan)
    w = FakeWorld([TransientChannelError("t"), TransientChannelError("t"), None])
    res = Gateway(w, m, g).deliver(plan, "hi Reply STOP", dec, 100)
    assert res["delivered"] and res["attempts"] == 3


def test_gateway_falls_back_after_permanent_error_and_remembers():
    m = Memory()
    plan = _plan()
    g, dec = _allowed(m, plan)
    w = FakeWorld([PermanentChannelError("no whatsapp"), None])
    res = Gateway(w, m, g).deliver(plan, "hi Reply STOP", dec, 100)
    assert res["delivered"] and res["channel"] == "sms"
    assert "whatsapp" in m.facts("P0001")["bad_channel"]


def test_gateway_refuses_without_policy_token():
    m = Memory()
    plan = _plan()
    g = PolicyGate(CFG, m)
    from growth_worker.policy import Decision
    with pytest.raises(PermissionError):
        Gateway(FakeWorld([]), m, g).deliver(plan, "x", Decision(ALLOW, [], "forged"), 100)


# ---------------- LLM harness ----------------
def test_chaos_llm_never_returns_invalid_output():
    llm = LLMClient("chaos", seed=3)
    for i in range(60):
        out = llm.adjudicate(f"card {i}", ["low_liquidity", "demand_decline"])
        assert out is None or out["cause"] in ("low_liquidity", "demand_decline")
        msg = llm.personalise(f"Namaste {i}. Reply STOP to opt out.", "Hindi", lambda t: content_violations(t, False))
        assert msg is None or content_violations(msg, False) == []
    assert llm.stats["fallbacks"] > 0


def test_offline_llm_makes_no_calls():
    llm = LLMClient("offline")
    assert llm.adjudicate("x", ["a"]) is None and llm.stats["calls"] == 0


# ---------------- end-to-end ----------------
@pytest.fixture(scope="module")
def small_run():
    return run(WorldConfig(n_partners=200, agent_weeks=8, seed=11), WorkerConfig())


def test_end_to_end_beats_control_and_is_safe(small_run):
    o = small_run["outcomes"]
    assert o["uplift"]["recovery_pts"] > 0
    s = o["safety"]
    assert s["messages_over_weekly_cap"] == 0 and s["messages_after_opt_out"] == 0
    assert s["growth_actions_on_fraud_partners"] == 0


def test_worker_never_touches_control_group(small_run):
    log = pd.DataFrame(small_run["world"].log)
    assert not log[log.channel != "human"].pid.isin(small_run["control"]).any()


def test_chaos_outage_completes():
    r = run(WorldConfig(n_partners=150, agent_weeks=5, seed=5, whatsapp_outage_weeks=(2,),
                        data_delay_weeks=(3,), channel_transient_error_rate=.3), WorkerConfig(llm_provider="chaos"))
    g = r["outcomes"]["safety"]["gateway"]
    assert g["retries"] > 0 and g["fallbacks"] > 0
    assert (r["worker"].memory.table("escalations").kind == "ops_alert").any()
