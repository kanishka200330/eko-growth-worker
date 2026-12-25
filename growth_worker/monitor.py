"""
MONITOR: turn raw transaction data into one row of business-health features per partner.

Everything here is observable data a real company has (transactions, failures, tickets),
never the simulator's hidden state.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import COMMISSION_PER_TXN, FLOAT_SERVICES

COMMISSION = np.array(COMMISSION_PER_TXN)
FLOAT_MASK = np.array(FLOAT_SERVICES)
INSUFF, BIO = 0, 1


def _window(arr, t, start, end):
    """Slice days [t-start, t-end) safely."""
    a, b = max(0, t - start), max(0, t - end)
    return arr[a:b]


def compute_features(obs: dict, profiles: list[dict], tickets: list[dict]) -> pd.DataFrame:
    t = obs["day"]
    succ, fail = obs["succ"], obs["fail"]
    attempts = succ + fail.sum(-1)                         # (D, P, S)
    earn = (succ * COMMISSION).sum(-1)                     # (D, P)
    P = earn.shape[1]

    def esum(a, b):
        return _window(earn, t, a, b).sum(0)

    earn_7, earn_28, earn_prev28 = esum(7, 0), esum(28, 0), esum(56, 28)
    earn_30, earn_prev30 = esum(30, 0), esum(60, 30)
    att_day = attempts.sum(-1)                             # (D, P)
    any_txn = att_day > 0
    last_idx = np.where(any_txn.any(0), t - 1 - np.argmax(any_txn[::-1], axis=0), -1)
    days_since = np.where(last_idx >= 0, t - 1 - last_idx, 9999)

    f14, a14 = _window(fail, t, 14, 0).sum(0), _window(attempts, t, 14, 0).sum(0)   # (P,S,R), (P,S)
    float_att = a14[:, FLOAT_MASK].sum(1)
    insuff_share = np.divide(f14[:, FLOAT_MASK, INSUFF].sum(1), float_att, out=np.zeros(P), where=float_att > 0)
    bio_share = np.divide(f14[:, 0, BIO], a14[:, 0], out=np.zeros(P), where=a14[:, 0] > 0)
    f7, a7 = _window(fail, t, 7, 0).sum(0), _window(attempts, t, 7, 0).sum(0)
    fa7 = a7[:, FLOAT_MASK].sum(1)
    insuff_share_7 = np.divide(f7[:, FLOAT_MASK, INSUFF].sum(1), fa7, out=np.zeros(P), where=fa7 > 0)
    bio_share_7 = np.divide(f7[:, 0, BIO], a7[:, 0], out=np.zeros(P), where=a7[:, 0] > 0)
    tot_att = a14.sum(1)
    fail_share = np.divide(f14.sum((1, 2)), tot_att, out=np.zeros(P), where=tot_att > 0)
    services_used = (_window(attempts, t, 56, 0).sum(0) > 0).sum(1)

    # money-transfer behaviour (fraud signals): last 14 days vs own history (days 98..14 ago)
    dv, dn = obs["dmt_value"], obs["dmt_night"]
    dmt_cnt = attempts[:, :, 1]
    c_now, c_hist = _window(dmt_cnt, t, 14, 0).sum(0), _window(dmt_cnt, t, 98, 14).sum(0)
    v_now, v_hist = _window(dv, t, 14, 0).sum(0), _window(dv, t, 98, 14).sum(0)
    avg_now = np.divide(v_now, c_now, out=np.zeros(P), where=c_now > 0)
    avg_hist = np.divide(v_hist, c_hist, out=np.full(P, np.nan), where=c_hist > 0)
    dmt_value_ratio = np.where(np.isnan(avg_hist) | (avg_hist == 0), np.where(avg_now > 0, 1.0, 0.0), avg_now / np.where(avg_hist > 0, avg_hist, 1))
    night_share = np.divide(_window(dn, t, 14, 0).sum(0), c_now, out=np.zeros(P), where=c_now > 0)
    dmt_count_ratio = np.divide(c_now / 14, c_hist / 84, out=np.zeros(P), where=c_hist > 0)

    fresh = obs["reported"][t - 1] if t > 0 else np.ones(P, bool)

    df = pd.DataFrame(profiles)[["pid", "name", "shop_name", "state", "district", "tier", "language", "onboard_day"]]
    df = df.assign(
        earn_7=earn_7, earn_28=earn_28, earn_prev28=earn_prev28, earn_30=earn_30, earn_prev30=earn_prev30,
        growth_28=np.divide(earn_28 - earn_prev28, earn_prev28, out=np.zeros(P), where=earn_prev28 > 0),
        mom_growth=np.divide(earn_30 - earn_prev30, earn_prev30, out=np.zeros(P), where=earn_prev30 > 0),
        active_days_28=_window(any_txn, t, 28, 0).sum(0), days_since_last_txn=days_since,
        lifetime_txns=att_day.sum(0), insuff_share=insuff_share, bio_share=bio_share,
        insuff_share_7=insuff_share_7, bio_share_7=bio_share_7, fail_share=fail_share,
        services_used=services_used, dmt_value_ratio=dmt_value_ratio, dmt_count_ratio=dmt_count_ratio,
        night_share=night_share, dmt_avg_value=avg_now, fresh=fresh, age_days=t - df["onboard_day"].to_numpy(),
    )
    # peer benchmark: median 28-day earnings of ACTIVE partners in the same tier
    active = df["active_days_28"] >= 10
    peer = df[active].groupby("tier")["earn_28"].median()
    df["peer_earn_28"] = df["tier"].map(peer).fillna(df.loc[active, "earn_28"].median())
    df["earn_vs_peer"] = df["earn_28"] / df["peer_earn_28"]

    open_t = {}
    for tk in tickets:
        if tk["status"] == "open":   # an open complaint is open, however old
            open_t.setdefault(tk["pid"], []).append(tk["category"])
    df["open_tickets"] = df["pid"].map(lambda p: ",".join(sorted(set(open_t.get(p, [])))))
    df["status"] = df.apply(_status, axis=1)
    return df.set_index("pid")


def _status(r) -> str:
    if r.lifetime_txns == 0:
        return "never_activated" if r.age_days > 7 else "new"
    if r.days_since_last_txn >= 14:
        return "inactive"
    if r.growth_28 <= -0.20:
        return "declining"
    if r.earn_vs_peer < 0.6:
        return "underperforming"
    if r.growth_28 >= 0.05:
        return "growing"
    return "stable"


def portfolio_kpis(df: pd.DataFrame) -> dict:
    """Portfolio summary for one group of partners (the worker's weekly report)."""
    eligible = df[df["earn_prev30"] > 0]
    return {
        "partners": int(len(df)),
        "earnings_last_30d": float(df["earn_30"].sum()),
        "avg_monthly_earnings": float(df["earn_30"].mean()),
        "pct_mom_growth": float((eligible["mom_growth"] > 0).mean() * 100) if len(eligible) else 0.0,
        "pct_active_28d": float((df["active_days_28"] > 0).mean() * 100),
        "status_counts": df["status"].value_counts().to_dict(),
    }
