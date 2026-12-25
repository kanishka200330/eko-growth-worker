"""Turn a run into evidence: CSV exports, charts and a self-contained HTML report."""
from __future__ import annotations

import base64
import html
import io
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .config import SERVICES

BLUE, ORANGE, GREY = "#2563EB", "#F97316", "#6B7280"


def _img(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def export(result: dict, out: Path) -> dict:
    """Write synthetic data + worker records as CSV, return chart images (base64)."""
    w, wk = result["world"], result["worker"]
    out.mkdir(parents=True, exist_ok=True)
    data = out / "data"
    data.mkdir(exist_ok=True)
    prof = pd.DataFrame(w.profiles())
    prof["group"] = np.where(prof.pid.isin(result["treatment"]), "treatment", "control")
    prof.to_csv(data / "partners.csv", index=False)
    earn = w.earnings()
    dates = [str(w.date(d)) for d in range(earn.shape[0])]
    daily = pd.DataFrame(earn, columns=prof.pid, index=dates)
    daily.index.name = "date"
    daily.round(2).to_csv(data / "daily_commission_by_partner.csv")
    txn = pd.DataFrame(w.succ[: w.day].sum(1), columns=SERVICES, index=dates)
    txn.index.name = "date"
    txn.to_csv(data / "daily_successful_txns_by_service.csv")
    pd.DataFrame(w.tickets).to_csv(data / "support_tickets.csv", index=False)
    for t in ("interventions", "escalations", "messages", "facts"):
        wk.memory.table(t).to_csv(out / f"{t}.csv", index=False)
    (out / "weekly_reports.json").write_text(json.dumps(wk.reports, indent=1, default=str))
    (out / "outcomes.json").write_text(json.dumps(result["outcomes"], indent=1, default=str))

    imgs = {}
    s = w.agent_start_day
    t_idx = prof.index[prof.group == "treatment"]
    c_idx = prof.index[prof.group == "control"]
    roll = pd.DataFrame({"treatment": earn[:, t_idx].mean(1), "control": earn[:, c_idx].mean(1)}, index=pd.to_datetime(dates))
    roll = roll.rolling(28).sum()
    roll = roll / roll.iloc[s - 1] * 100
    fig, ax = plt.subplots(figsize=(10, 4))
    ax.plot(roll.index, roll.treatment, color=BLUE, label="Managed by the AI worker (treatment)")
    ax.plot(roll.index, roll.control, color=GREY, label="Business as usual (control)")
    ax.axvline(pd.to_datetime(dates[s]), color=ORANGE, ls="--")
    ax.text(pd.to_datetime(dates[s]), ax.get_ylim()[1], " worker goes live", color=ORANGE, va="top")
    ax.set_title("Average partner earnings, rolling 28 days (index: 100 = day before go-live)")
    ax.legend(loc="upper left", frameon=False)
    ax.grid(alpha=.3)
    imgs["earnings"] = _img(fig)

    reps = wk.reports
    acts = pd.DataFrame([r["actions"] for r in reps]).fillna(0)
    acts.index = [f"W{r['week']}" if "week" in r else str(i + 1) for i, r in enumerate(reps)]
    esc = pd.DataFrame([r["escalations"] for r in reps]).fillna(0)
    fig, axes = plt.subplots(1, 2, figsize=(12, 4))
    acts.plot(kind="bar", stacked=True, ax=axes[0], colormap="tab20", width=.8)
    axes[0].set_title("Actions taken per weekly cycle")
    axes[0].legend(fontsize=7, ncol=2, frameon=False)
    if not esc.empty:
        esc.index = acts.index[: len(esc)]
        esc.plot(kind="bar", stacked=True, ax=axes[1], color=[ORANGE, BLUE, GREY, "#93C5FD", "#FDBA74", "#1E3A8A"])
        axes[1].legend(fontsize=7, frameon=False)
    axes[1].set_title("Escalations to humans per cycle")
    imgs["actions"] = _img(fig)

    conf = pd.DataFrame(result["outcomes"]["diagnosis"].get("confusion", {})).fillna(0)
    if not conf.empty:
        fig, ax = plt.subplots(figsize=(8, 5.5))
        m = conf.values
        ax.imshow(m, cmap="Blues")
        ax.set_xticks(range(len(conf.columns)), conf.columns, rotation=40, ha="right", fontsize=8)
        ax.set_yticks(range(len(conf.index)), conf.index, fontsize=8)
        for i in range(m.shape[0]):
            for j in range(m.shape[1]):
                if m[i, j]:
                    ax.text(j, i, int(m[i, j]), ha="center", va="center", fontsize=7,
                            color="white" if m[i, j] > m.max() / 2 else "black")
        ax.set_xlabel("worker's diagnosis (rows = hidden truth)")
        ax.set_title("Diagnosis vs hidden truth (all diagnoses in the run)")
        imgs["confusion"] = _img(fig)
    return imgs


def html_report(result: dict, out: Path, title="AI Growth Worker – run report") -> Path:
    imgs = export(result, out)
    o, wk = result["outcomes"], result["worker"]
    t, c, u, s, d = o["treatment"], o["control"], o["uplift"], o["safety"], o["diagnosis"]

    def row(label, a, b, fmt="{:,.1f}"):
        return f"<tr><td>{label}</td><td>{fmt.format(a)}</td><td>{fmt.format(b)}</td></tr>"

    kpi = "".join([
        row("Avg monthly earnings per partner, before (₹)", t["avg_monthly_earnings_pre"], c["avg_monthly_earnings_pre"], "{:,.0f}"),
        row("Avg monthly earnings per partner, last 4 weeks (₹)", t["avg_monthly_earnings_post"], c["avg_monthly_earnings_post"], "{:,.0f}"),
        row("Change in earnings (%)", t["earnings_change_pct"], c["earnings_change_pct"]),
        row("Partners with month-on-month growth (%)", t["pct_partners_mom_growth"], c["pct_partners_mom_growth"]),
        row("Partners with a problem at start that recovered (%)", t["problem_recovery_pct"], c["problem_recovery_pct"]),
        row("Dormant partners reactivated (%)", t["reactivation_pct"], c["reactivation_pct"]),
        row("Fraud-risk cases placed under human review (%)", t["fraud_cases_under_review_pct"], c["fraud_cases_under_review_pct"]),
    ])
    inter = wk.memory.table("interventions")
    sample = inter[inter.status == "closed"].sample(min(8, (inter.status == "closed").sum()), random_state=1) if len(inter) else inter
    trows = ""
    for _, r in sample.iterrows():
        plan, oc = json.loads(r.plan), json.loads(r.outcome or "{}")
        trows += (f"<tr><td>{r.pid}</td><td>{r.day}</td><td>{r.cause}</td><td>{r.confidence:.2f}</td><td>{r.action}</td>"
                  f"<td>{html.escape(plan['target'])}</td><td>{'✅' if oc.get('success') else '❌'} {html.escape(oc.get('detail', ''))}</td></tr>")
    esc = wk.memory.table("escalations")
    erows = "".join(f"<tr><td>{r.pid}</td><td>{r.day}</td><td>{r.kind}</td><td>{r.priority}</td><td>{html.escape(str(r.reason))[:140]}</td></tr>"
                    for _, r in esc.head(10).iterrows())
    card = html.escape(esc[esc.kind.isin(["fraud_review", "grievance", "rm_followup"])].card.iloc[0]) if len(esc) else ""
    safety = "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in s.items() if not isinstance(v, dict))
    g = s.get("gateway", {})
    gw = "".join(f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in g.items())
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>{title}</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{{font-family:system-ui,Segoe UI,Arial;max-width:1100px;margin:24px auto;padding:0 16px;color:#111827}}
h1{{margin-bottom:4px}}.note{{color:#6B7280}}table{{border-collapse:collapse;width:100%;margin:8px 0 20px}}
td,th{{border-bottom:1px solid #E5E7EB;padding:6px 8px;text-align:left;font-size:14px}}th{{background:#F3F4F6}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:16px 0}}
.card{{background:#F3F4F6;border-radius:8px;padding:12px}}.big{{font-size:26px;font-weight:700;color:#2563EB}}
img{{max-width:100%}}pre{{background:#F9FAFB;padding:12px;border-radius:6px;white-space:pre-wrap;font-size:13px}}</style></head><body>
<h1>{title}</h1><p class="note">Synthetic data only. Randomised split: {t['partners']} partners managed by the worker,
{c['partners']} held out as control. All numbers below were produced by this run.</p>
<div class="cards">
<div class="card"><div class="big">{u['earnings_change_pts']:+.1f} pts</div>earnings growth vs control</div>
<div class="card"><div class="big">₹{u['monthly_earnings_gain_per_partner_did']:+,.0f}</div>per partner per month (difference-in-differences)</div>
<div class="card"><div class="big">{u['recovery_pts']:+.0f} pts</div>problem partners recovered vs control</div>
<div class="card"><div class="big">{s.get('messages_over_weekly_cap', 0) + s.get('messages_after_opt_out', 0) + s.get('growth_actions_on_fraud_partners', 0)}</div>guardrail violations</div>
</div>
<h2>Business outcome: treatment vs control</h2><table><tr><th>Metric</th><th>Treatment</th><th>Control</th></tr>{kpi}</table>
<img src="data:image/png;base64,{imgs['earnings']}">
<h2>What the worker did</h2><img src="data:image/png;base64,{imgs['actions']}">
<p>Cost: ₹{o['cost']['incentives_spent']:,.0f} incentives, {o['cost']['field_visits']} field visits, {o['cost']['digital_contacts']} digital contacts.</p>
<h3>Sample decisions and measured outcomes</h3><table><tr><th>Partner</th><th>Day</th><th>Diagnosed cause</th><th>Conf.</th><th>Action</th><th>Target</th><th>Outcome at follow-up</th></tr>{trows}</table>
<h2>Diagnosis quality</h2><p>Accuracy {d.get('accuracy_all', 0):.0%} over all diagnoses, {d.get('accuracy_when_confident') or 0:.0%} when confident enough to act;
fraud/grievance partners escalated: {d.get('human_cases_escalated_pct', 0):.0f}%.</p>
{"<img src='data:image/png;base64," + imgs['confusion'] + "'>" if 'confusion' in imgs else ''}
<h2>Escalations to humans (first 10)</h2><table><tr><th>Partner</th><th>Day</th><th>Type</th><th>Priority</th><th>Reason</th></tr>{erows}</table>
<h3>Example case card handed to a human</h3><pre>{card}</pre>
<h2>Safety audit (from the simulator's ground-truth log)</h2><table>{safety}</table>
<h3>Failure handling (channel gateway)</h3><table>{gw}</table>
</body></html>"""
    path = out / "report.html"
    path.write_text(page, encoding="utf-8")
    return path
