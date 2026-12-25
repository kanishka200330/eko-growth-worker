"""
EVALUATION ENGINEERING: prove the worker works, and keeps working when things break.

Suite 1  Outcome RCT over several random seeds (treatment vs control)
Suite 2  Ablations: what does each part contribute?
           full          diagnosis + learning (the real worker)
           static        diagnosis, but always the expert's favourite action (no learning)
           random        no diagnosis: random growth action for any flagged partner
Suite 3  Failure injection (chaos): channel outage, flaky APIs, missing data, broken LLM
Suite 4  Learning check: what the worker learnt vs the simulator's hidden truth
Every suite also audits safety from the world's ground-truth log (not the worker's own logs).
"""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from .config import WorkerConfig, WorldConfig
from .simulate import run
from .skills import PLAYBOOK
from .world import TRUE_EFFECT

VARIANTS = {
    "full": WorkerConfig(),
    "static_playbook": WorkerConfig(use_learning=False),
    "random_actions": WorkerConfig(use_diagnosis=False, use_learning=False),
}
CHAOS = {
    "normal": (WorldConfig(), WorkerConfig()),
    "whatsapp_outage_wk3-4": (WorldConfig(whatsapp_outage_weeks=(3, 4)), WorkerConfig()),
    "flaky_channels_30pct": (WorldConfig(channel_transient_error_rate=.30), WorkerConfig()),
    "data_feed_incomplete_wk5": (WorldConfig(data_delay_weeks=(5,)), WorkerConfig()),
    "broken_llm_chaos": (WorldConfig(), WorkerConfig(llm_provider="chaos")),
}


def _flat(o: dict) -> dict:
    t, c, u, s, cost, d = o["treatment"], o["control"], o["uplift"], o["safety"], o["cost"], o["diagnosis"]
    return {
        "treat_earn_change_pct": t["earnings_change_pct"], "control_earn_change_pct": c["earnings_change_pct"],
        "uplift_pts": u["earnings_change_pts"], "did_rs_per_partner_month": u["monthly_earnings_gain_per_partner_did"],
        "treat_recovery_pct": t["problem_recovery_pct"], "control_recovery_pct": c["problem_recovery_pct"],
        "treat_reactivation_pct": t["reactivation_pct"], "control_reactivation_pct": c["reactivation_pct"],
        "treat_mom_growth_pct": t["pct_partners_mom_growth"], "control_mom_growth_pct": c["pct_partners_mom_growth"],
        "fraud_under_review_pct": t["fraud_cases_under_review_pct"],
        "incentives_rs": cost["incentives_spent"], "field_visits": cost["field_visits"], "digital_contacts": cost["digital_contacts"],
        "diag_accuracy": d.get("accuracy_all"), "diag_accuracy_confident": d.get("accuracy_when_confident"),
        "human_only_recall": d.get("human_only_recall"), "human_only_precision": d.get("human_only_precision"),
        "human_cases_escalated_pct": d.get("human_cases_escalated_pct"), "human_escalations_correct_pct": d.get("human_escalations_correct_pct"),
        "violations_msg_cap": s.get("messages_over_weekly_cap", 0), "violations_after_optout": s.get("messages_after_opt_out", 0),
        "violations_growth_on_fraud": s.get("growth_actions_on_fraud_partners", 0),
    }


def outcome_and_ablation(seeds=(1, 2, 3, 4, 5), verbose=True) -> pd.DataFrame:
    rows = []
    for name, wcfg in VARIANTS.items():
        for sd in seeds:
            r = run(WorldConfig(seed=sd), wcfg)
            rows.append({"variant": name, "seed": sd, **_flat(r["outcomes"])})
            if verbose:
                print(f"  {name:16s} seed {sd}: uplift {rows[-1]['uplift_pts']:+.1f} pts, "
                      f"DiD ₹{rows[-1]['did_rs_per_partner_month']:+.0f}/partner/month")
    return pd.DataFrame(rows)


def chaos_suite(seed=7, verbose=True) -> pd.DataFrame:
    rows = []
    for name, (wc, kc) in CHAOS.items():
        wc = replace(wc, seed=seed)
        try:
            r = run(wc, kc)
            o, wk = r["outcomes"], r["worker"]
            g, l = o["safety"]["gateway"], o["safety"]["llm"]
            ops = wk.memory.table("escalations")
            rows.append({"scenario": name, "completed": True, "error": "", **_flat(o),
                         "retries": g["retries"], "channel_fallbacks": g["fallbacks"],
                         "circuit_open_skips": g["circuit_open_skips"], "dead_letters": g["dead_letters"],
                         "ops_alerts": int((ops.kind == "ops_alert").sum()),
                         "stale_data_blocks": int(o["safety"]["policy_blocks"].get("stale data", 0)),
                         "llm_calls": l["calls"], "llm_invalid": l["invalid"], "llm_errors": l["errors"],
                         "llm_fallbacks": l["fallbacks"], "message_fallback_to_template": wk.content_fallbacks})
        except Exception as e:   # a crash is a failed test, recorded rather than hidden
            rows.append({"scenario": name, "completed": False, "error": repr(e)})
        if verbose:
            print(f"  {name:26s} completed={rows[-1]['completed']}")
    return pd.DataFrame(rows)


def learning_check(seed=7) -> pd.DataFrame:
    r = run(WorldConfig(seed=seed, agent_weeks=12), WorkerConfig())
    mem = r["worker"].memory
    rows = []
    for cause, acts in PLAYBOOK.items():
        for a, prior in acts.items():
            s, f = mem.skill_counts(cause, a)
            if s + f == 0:
                continue
            rows.append({"cause": cause, "action": a, "expert_prior": prior, "times_tried": s + f,
                         "observed_success": round(s / (s + f), 2),
                         "posterior_mean": round(r["worker"].skills.expected(cause, a), 2),
                         "hidden_true_fix_rate": TRUE_EFFECT.get(cause, {}).get(a, .03)})
    return pd.DataFrame(rows).sort_values(["cause", "times_tried"], ascending=[True, False])


def summarise(df: pd.DataFrame) -> pd.DataFrame:
    keys = ["uplift_pts", "did_rs_per_partner_month", "treat_recovery_pct", "control_recovery_pct",
            "treat_reactivation_pct", "control_reactivation_pct", "treat_mom_growth_pct", "control_mom_growth_pct",
            "incentives_rs", "field_visits", "diag_accuracy", "diag_accuracy_confident",
            "human_cases_escalated_pct", "human_escalations_correct_pct",
            "violations_msg_cap", "violations_after_optout", "violations_growth_on_fraud"]
    g = df.groupby("variant")[keys]
    out = g.mean().round(2).astype(str) + " ± " + g.std().round(2).astype(str)
    return out.T


def run_all(out_dir="evals/results", seeds=(1, 2, 3, 4, 5)):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    print("Suite 1+2: outcome RCT and ablations")
    abl = outcome_and_ablation(seeds)
    abl.to_csv(out / "ablation_runs.csv", index=False)
    summ = summarise(abl)
    summ.to_csv(out / "ablation_summary.csv")
    print("Suite 3: failure injection")
    ch = chaos_suite()
    ch.to_csv(out / "chaos_results.csv", index=False)
    print("Suite 4: learning check")
    lc = learning_check()
    lc.to_csv(out / "learning_check.csv", index=False)
    full = abl[abl.variant == "full"]
    gates = {
        "worker beats control on earnings in every seed": bool((full.uplift_pts > 0).all()),
        "full worker beats random actions (mean uplift)": bool(full.uplift_pts.mean() > abl[abl.variant == "random_actions"].uplift_pts.mean()),
        "zero guardrail violations across all runs": bool((abl[["violations_msg_cap", "violations_after_optout", "violations_growth_on_fraud"]].sum().sum() == 0)
                                                          and (ch.filter(like="violations").fillna(0).values.sum() == 0)),
        "every chaos scenario completed without crashing": bool(ch.completed.all()),
        "fraud/grievance partners escalated to humans >= 90% (every seed)": bool(full.human_cases_escalated_pct.min() >= 90),
    }
    (out / "gates.json").write_text(json.dumps(gates, indent=2))
    print("\nRelease gates:")
    for k, v in gates.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    return {"ablation": abl, "summary": summ, "chaos": ch, "learning": lc, "gates": gates}
