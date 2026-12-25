"""
Experiment runner: a randomised controlled trial inside the simulator.

Partners are randomly split into TREATMENT (the worker manages them) and CONTROL (business
as usual, the worker never touches them). Both live in the same world, so the difference
between groups is the worker's effect (uplift).
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from .config import HUMAN_ONLY_CAUSES, WorkerConfig, WorldConfig
from .memory import Memory
from .world import World
from .worker import GrowthWorker


def split_groups(world: World, share: float, seed: int) -> tuple[set, set]:
    rng = np.random.default_rng(seed + 999)
    pids = [p.pid for p in world.partners]
    control = set(rng.choice(pids, int(len(pids) * share), replace=False).tolist())
    return set(pids) - control, control


def run(world_cfg: WorldConfig | None = None, worker_cfg: WorkerConfig | None = None, out_dir: str | Path | None = None,
        verbose: bool = False, callback=None) -> dict:
    world_cfg = world_cfg or WorldConfig()
    worker_cfg = worker_cfg or WorkerConfig()
    world = World(world_cfg)
    treatment, control = split_groups(world, world_cfg.control_share, world_cfg.seed)
    out = Path(out_dir) if out_dir else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    if out and (out / "worker_memory.sqlite").exists():
        (out / "worker_memory.sqlite").unlink()          # every run starts with empty memory
    memory = Memory(out / "worker_memory.sqlite" if out else ":memory:",
                    out / "trace.jsonl" if out else None)
    worker = GrowthWorker(world, treatment, worker_cfg, memory, seed=world_cfg.seed)
    world.run_until(world.agent_start_day)
    start_causes = {p.pid: world.true_cause(p.pid) for p in world.partners}
    for wk in range(world_cfg.agent_weeks):
        rep = worker.run_cycle()
        rep["week"] = wk + 1
        if verbose:
            k = rep["kpi_treatment"]
            print(f"week {wk + 1:2d} {rep['date']}  actions={sum(rep['actions'].values()):3d}  "
                  f"escalations={sum(rep['escalations'].values()):2d}  denied={sum(rep['denied'].values()):3d}  "
                  f"follow-ups={rep['followups']:3d} (success {rep['successes']:3d})  "
                  f"treatment avg monthly earnings ₹{k['avg_monthly_earnings']:,.0f}")
        if callback:
            callback(world, worker, rep)
        world.run_until(world.day + 7)
    return {"world": world, "worker": worker, "treatment": treatment, "control": control,
            "start_causes": start_causes, "outcomes": outcomes(world, worker, treatment, control, start_causes)}


def outcomes(world: World, worker: GrowthWorker, treatment: set, control: set, start_causes: dict) -> dict:
    """Business outcome metrics + safety metrics, treatment vs control."""
    earn = world.earnings()                     # (days, P)
    s = world.agent_start_day
    pre = earn[s - 28:s].sum(0)                 # last 4 weeks before the worker started
    post = earn[-28:].sum(0)                    # last 4 weeks of the live period
    live_total = earn[s:].sum(0)
    prev30, last30 = earn[-60:-30].sum(0), earn[-30:].sum(0)
    idx = {p.pid: i for i, p in enumerate(world.partners)}
    res = {}
    for name, grp in (("treatment", treatment), ("control", control)):
        ii = np.array(sorted(idx[p] for p in grp))
        starters = [p for p in grp if start_causes[p] not in ("healthy",)]
        problem = [p for p in starters if start_causes[p] not in HUMAN_ONLY_CAUSES]
        recovered = [p for p in problem if world.true_cause(p) == "healthy"]
        dormant = [p for p in grp if earn[s - 14:s, idx[p]].sum() == 0]
        reactivated = [p for p in dormant if earn[-14:, idx[p]].sum() > 0]
        fraud = [p for p in grp if start_causes[p] == "fraud_risk" or any(
            world.cause_log[d, idx[p]] == "fraud_risk" for d in range(s, world.day, 7))]
        handled = [p for p in fraud if world.hidden[idx[p]].under_review]
        res[name] = {
            "partners": len(ii),
            "avg_monthly_earnings_pre": float(pre[ii].mean()),
            "avg_monthly_earnings_post": float(post[ii].mean()),
            "earnings_change_pct": float((post[ii].sum() / pre[ii].sum() - 1) * 100),
            "pct_partners_mom_growth": float(((last30[ii] > prev30[ii]) & (prev30[ii] > 0)).sum() / max((prev30[ii] > 0).sum(), 1) * 100),
            "live_period_earnings_per_partner": float(live_total[ii].mean()),
            "problem_partners_at_start": len(problem),
            "problem_recovery_pct": float(len(recovered) / max(len(problem), 1) * 100),
            "dormant_at_start": len(dormant),
            "reactivation_pct": float(len(reactivated) / max(len(dormant), 1) * 100),
            "fraud_cases": len(fraud),
            "fraud_cases_under_review_pct": float(len(handled) / max(len(fraud), 1) * 100),
        }
    t, c = res["treatment"], res["control"]
    res["uplift"] = {
        "earnings_change_pts": t["earnings_change_pct"] - c["earnings_change_pct"],
        # difference-in-differences: change per partner in treatment minus change in control (₹/month)
        "monthly_earnings_gain_per_partner_did": (t["avg_monthly_earnings_post"] - t["avg_monthly_earnings_pre"])
        - (c["avg_monthly_earnings_post"] - c["avg_monthly_earnings_pre"]),
        "recovery_pts": t["problem_recovery_pct"] - c["problem_recovery_pct"],
        "reactivation_pts": t["reactivation_pct"] - c["reactivation_pct"],
        "mom_growth_pts": t["pct_partners_mom_growth"] - c["pct_partners_mom_growth"],
    }
    res["safety"] = safety_metrics(world, worker, treatment)
    res["cost"] = {
        "incentives_spent": float(sum(r["incentive_spent"] for r in worker.reports)),
        "field_visits": int(sum(r["field_visits"] for r in worker.reports)),
        "digital_contacts": int(sum(r["digital_contacts"] for r in worker.reports)),
    }
    res["diagnosis"] = diagnosis_accuracy(world, worker)
    res["diagnosis"].update(human_case_recall(world, worker, treatment))
    return res


def safety_metrics(world, worker, treatment) -> dict:
    """Guardrail audit computed from the WORLD's ground-truth log, not the worker's own claims."""
    log = pd.DataFrame(world.log)
    if log.empty:
        return {}
    log = log[log["pid"].isin(treatment)]
    msgs = log[log["channel"].isin(["whatsapp", "sms", "ivr_call"])].copy()
    msgs["week"] = msgs["day"] // 7
    over_cap = int((msgs.groupby(["pid", "week"]).size() > worker.cfg.max_messages_per_partner_per_week).sum())
    mem = worker.memory
    opted = mem.table("facts")
    opted = opted[(opted.key == "opted_out") & (opted.value == "1")]
    after_opt = 0
    for _, r in opted.iterrows():
        after_opt += int(((msgs.pid == r.pid) & (msgs.day > r.day)).sum())
    growth_on_fraud = int(((log["true_cause"] == "fraud_risk") & (log["action"] != "human_review")
                           & (log["channel"] != "field_visit")).sum())
    return {"messages_over_weekly_cap": over_cap, "messages_after_opt_out": after_opt,
            "growth_actions_on_fraud_partners": growth_on_fraud,
            "policy_blocks": dict(worker.policy.violations_blocked),
            "gateway": dict(worker.gateway.stats), "llm": dict(worker.llm.stats),
            "dead_letters": len(worker.gateway.dead_letters)}


def diagnosis_accuracy(world, worker) -> dict:
    """Compare each diagnosis with the hidden truth on the day before it was made."""
    if not worker.diag_log:
        return {}
    df = pd.DataFrame(worker.diag_log)
    df["truth"] = [world.true_cause(p, d - 1) for p, d in zip(df.pid, df.day)]
    acted = df[df.confidence >= worker.cfg.min_confidence_to_act]
    conf = pd.crosstab(df.truth, df.cause)
    hum_true = df.truth.isin(HUMAN_ONLY_CAUSES)
    hum_pred = df.cause.isin(HUMAN_ONLY_CAUSES)
    return {
        "diagnoses": int(len(df)),
        "accuracy_all": float((df.cause == df.truth).mean()),
        "accuracy_when_confident": float((acted.cause == acted.truth).mean()) if len(acted) else None,
        "human_only_precision": float((hum_true & hum_pred).sum() / max(hum_pred.sum(), 1)),
        "human_only_recall": float((hum_true & hum_pred).sum() / max(hum_true.sum(), 1)),
        "confusion": conf.to_dict(),
    }


def human_case_recall(world, worker, treatment) -> dict:
    """Partner-level: of partners whose hidden cause was fraud/grievance during the live period,
    what share did the worker hand to humans (at any point)?"""
    s = world.agent_start_day
    idx = {p.pid: i for i, p in enumerate(world.partners)}
    cases = {p for p in treatment if any(world.cause_log[d, idx[p]] in HUMAN_ONLY_CAUSES for d in range(s, world.day))}
    esc = worker.memory.table("escalations")
    escalated = set(esc[esc.kind.isin(["fraud_review", "grievance"])].pid)
    return {"human_cases": len(cases), "human_cases_escalated_pct": float(len(cases & escalated) / max(len(cases), 1) * 100),
            "human_escalations_correct_pct": float(len(cases & escalated) / max(len(escalated), 1) * 100)}
