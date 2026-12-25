"""
Command line interface.

  python -m growth_worker demo                  # one full run, narrated, + HTML report (runs/demo)
  python -m growth_worker demo --chaos outage   # same, with a WhatsApp outage injected
  python -m growth_worker explain P0123         # the worker's full case file for one partner
  python -m growth_worker eval                  # evaluation suite (5 seeds, ablations, chaos)
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
from dataclasses import replace
from pathlib import Path

from .config import WorkerConfig, WorldConfig

CHAOS = {"none": {}, "outage": {"whatsapp_outage_weeks": (3, 4)}, "flaky": {"channel_transient_error_rate": .3},
         "stale": {"data_delay_weeks": (5,)}}


def _say(msg, pause):
    print(msg, flush=True)
    if pause:
        time.sleep(pause)


def demo(args):
    from .report import html_report
    from .simulate import run
    wc = replace(WorldConfig(seed=args.seed), **CHAOS[args.chaos])
    kc = WorkerConfig(llm_provider=args.llm)
    out = Path(args.out)
    p = args.pause
    _say("=" * 78, 0)
    _say(" AUTONOMOUS MICRO-ENTREPRENEUR GROWTH WORKER  (synthetic data)", 0)
    _say("=" * 78, p)
    _say(f"Portfolio: {wc.n_partners} retail partners | history: {wc.baseline_weeks} weeks | worker live: {wc.agent_weeks} weeks", 0)
    _say(f"Randomised hold-out: {wc.control_share:.0%} of partners are never touched (control group)", 0)
    _say(f"Failure injection: {args.chaos} | LLM provider: {args.llm}", p)
    shown = {"n": 0}

    def narrate(world, worker, rep):
        if rep["week"] == 1:
            k = rep["kpi_treatment"]
            _say(f"\n[MONITOR] week 1 portfolio: {k['status_counts']}", p)
        if shown["n"] < 3:
            for line in reversed(worker.memory.db.execute(
                    "SELECT pid, data FROM trace WHERE event='act' AND day=? ORDER BY rowid DESC LIMIT 40", (rep["day"],)).fetchall()):
                d = json.loads(line[1])
                if shown["n"] >= 3 or d["action"] == "diagnostic_survey":
                    continue
                shown["n"] += 1
                _say(f"\n[DIAGNOSE] {line[0]}: {d['cause']} (confidence {d['confidence']})  evidence: {d['evidence'][0]}", 0)
                _say(f"[PLAN]     {d['action']} via {d['channel']} | target: {d['target']}", 0)
                _say(f"[ACT]      message: {d['message'][:150]}...", p)
                break
        e, a = rep["escalations"], rep["actions"]
        _say(f"week {rep['week']:2d} {rep['date']} | data {rep['data_coverage']:.0%} | actions {sum(a.values()):3d} "
             f"| surveys {rep['surveys']:2d} | escalated {sum(e.values()):2d} {dict(e) if e else ''} | blocked by policy "
             f"{sum(rep['denied'].values()):3d} | follow-ups {rep['followups']:3d} ({rep['successes']} worked)", p / 3)

    r = run(wc, kc, out_dir=out, callback=narrate)
    o = r["outcomes"]
    t, c, u, s = o["treatment"], o["control"], o["uplift"], o["safety"]
    _say("\n" + "=" * 78, 0)
    _say(" OUTCOME (treatment vs control)", 0)
    _say("=" * 78, 0)
    _say(f" Earnings change: treatment {t['earnings_change_pct']:+.1f}% | control {c['earnings_change_pct']:+.1f}% "
         f"-> uplift {u['earnings_change_pts']:+.1f} pts (₹{u['monthly_earnings_gain_per_partner_did']:+,.0f}/partner/month)", 0)
    _say(f" Problem partners recovered: {t['problem_recovery_pct']:.0f}% vs {c['problem_recovery_pct']:.0f}% | "
         f"dormant reactivated: {t['reactivation_pct']:.0f}% vs {c['reactivation_pct']:.0f}%", 0)
    _say(f" Guardrail violations: messages over cap {s['messages_over_weekly_cap']}, after opt-out "
         f"{s['messages_after_opt_out']}, growth actions on fraud partners {s['growth_actions_on_fraud_partners']}", 0)
    g = s["gateway"]
    _say(f" Failure handling: {g['retries']} retries, {g['fallbacks']} channel fallbacks, {g['circuit_open_skips']} "
         f"circuit-breaker skips, {g['dead_letters']} dead letters", 0)
    path = html_report(r, out)
    _say(f"\nReport: {path}\nTrace:  {out / 'trace.jsonl'}\nMemory: {out / 'worker_memory.sqlite'}", 0)


def explain(args):
    db = sqlite3.connect(str(Path(args.run) / "worker_memory.sqlite"))
    print(f"Case file for {args.pid}\n")
    for day, event, data in db.execute("SELECT day, event, data FROM trace WHERE pid=? ORDER BY rowid", (args.pid,)):
        d = json.loads(data)
        d.pop("message", None) if not args.full else None
        print(f"day {day:3d}  {event:14s} {json.dumps(d, ensure_ascii=False)[:300]}")
    for row in db.execute("SELECT day, kind, reason, card FROM escalations WHERE pid=?", (args.pid,)):
        print(f"\nESCALATION day {row[0]} ({row[1]}): {row[2]}\n{row[3]}")


def evaluate(args):
    from .evals import run_all
    r = run_all(args.out, seeds=tuple(range(1, args.seeds + 1)))
    print(r["summary"].to_string())


def main():
    ap = argparse.ArgumentParser(prog="growth_worker")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo")
    d.add_argument("--seed", type=int, default=7)
    d.add_argument("--chaos", choices=list(CHAOS), default="none")
    d.add_argument("--llm", default="offline", choices=["offline", "anthropic", "openai_compatible", "chaos"])
    d.add_argument("--out", default="runs/demo")
    d.add_argument("--pause", type=float, default=0.0, help="seconds to pause between steps (for screen recording)")
    e = sub.add_parser("explain")
    e.add_argument("pid")
    e.add_argument("--run", default="runs/demo")
    e.add_argument("--full", action="store_true")
    v = sub.add_parser("eval")
    v.add_argument("--out", default="evals/results")
    v.add_argument("--seeds", type=int, default=5)
    args = ap.parse_args()
    {"demo": demo, "explain": explain, "eval": evaluate}[args.cmd](args)


if __name__ == "__main__":
    main()
