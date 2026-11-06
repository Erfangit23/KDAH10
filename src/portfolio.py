"""
Multi-asset portfolio engine.

Takes per-instrument trade lists (already simulated with price-based exits),
replays them on a shared timeline with a SINGLE equity curve, and sizes every
trade off current portfolio equity. This is what actually determines whether
a set of edges compounds or blows up together.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


@dataclass
class PFConfig:
    initial_equity: float = 10_000.0
    risk: dict | None = None          # inst -> fraction of equity risked per trade
    cost_bps: dict | None = None      # inst -> round-trip cost
    max_concurrent: int = 4
    max_portfolio_risk: float = 0.06  # total open risk as fraction of equity
    daily_loss_stop: float = 0.06     # halt new entries for the day
    max_leverage: float = 10.0


def run_portfolio(trades: dict[str, pd.DataFrame], cfg: PFConfig) -> tuple[pd.DataFrame, dict]:
    risk = cfg.risk or {k: 0.01 for k in trades}
    costs = cfg.cost_bps or {k: 0.0 for k in trades}

    # ---- build event list -------------------------------------------------
    entries = []
    for inst, tr in trades.items():
        if tr is None or not len(tr):
            continue
        t = tr.copy()
        t["inst"] = inst
        entries.append(t)
    if not entries:
        return pd.DataFrame(), {}
    ev = pd.concat(entries, ignore_index=True).sort_values("t_in").reset_index(drop=True)

    equity = cfg.initial_equity
    open_pos: list[dict] = []
    curve = []
    closed = []
    day = None
    day_start_eq = equity
    blocked = False

    def close_until(ts: pd.Timestamp):
        nonlocal equity, open_pos
        still = []
        for p in open_pos:
            if p["t_out"] <= ts:
                equity += p["pnl"]
                closed.append(p)
            else:
                still.append(p)
        open_pos = still

    for _, row in ev.iterrows():
        ts = row.t_in
        close_until(ts)

        d = pd.Timestamp(ts).date()
        if d != day:
            day = d
            day_start_eq = equity
            blocked = False
        if cfg.daily_loss_stop and (equity - day_start_eq) / day_start_eq <= -cfg.daily_loss_stop:
            blocked = True
        if blocked:
            continue
        if len(open_pos) >= cfg.max_concurrent:
            continue

        inst = row.inst
        dist = abs(row.entry - row.stop)
        if dist <= 0:
            continue
        open_risk = sum(abs(p["qty"]) * abs(p["entry"] - p["stop"]) for p in open_pos) / equity
        if open_risk + risk.get(inst, 0.01) > cfg.max_portfolio_risk:
            continue

        qty = risk.get(inst, 0.01) * equity / dist
        notional = qty * row.entry
        if notional > cfg.max_leverage * equity:
            qty = cfg.max_leverage * equity / row.entry

        cost = costs.get(inst, 0.0) / 1e4 * qty * row.entry
        pnl = (row.exit - row.entry) * row.side * qty - cost

        open_pos.append(dict(
            inst=inst, t_in=ts, t_out=row.t_out, entry=row.entry, exit=row.exit,
            stop=row.stop, side=row.side, qty=qty, pnl=pnl,
            risk_cash=risk.get(inst, 0.01) * equity, reason=row.reason,
        ))
        curve.append((ts, equity))

    close_until(pd.Timestamp.max.tz_localize("UTC") if ev.t_out.dt.tz is not None else pd.Timestamp.max)
    curve.append((ev.t_out.max(), equity))

    ct = pd.DataFrame(closed)
    eq = pd.DataFrame(curve, columns=["ts", "equity"]).sort_values("ts").reset_index(drop=True)
    stats = portfolio_stats(eq, ct, cfg.initial_equity)
    return ct, stats


def portfolio_stats(eq: pd.DataFrame, tr: pd.DataFrame, initial: float) -> dict:
    """Build a DAILY equity curve by booking each trade's PnL on its exit date.
    Sparse per-entry curves produce nonsense monthly stats, so we never use them."""
    if tr is None or not len(tr):
        return {}
    c = tr.sort_values("t_out").copy()
    c["ts"] = pd.to_datetime(c.t_out, utc=True).dt.tz_localize(None).dt.normalize()
    c["equity"] = initial + c.pnl.cumsum()
    s = c.set_index("ts")["equity"]
    s = s[~s.index.duplicated(keep="last")]
    idx = pd.date_range(s.index.min(), s.index.max(), freq="D")
    s = s.reindex(idx).ffill()

    daily = s
    dret = daily.pct_change().dropna()

    total = s.iloc[-1] / initial - 1
    days = max((s.index[-1] - s.index[0]).days, 1)
    years = days / 365.25
    cagr = (s.iloc[-1] / initial) ** (1 / years) - 1 if years > 0.2 else total
    run = s.cummax()
    dd = s / run - 1
    maxdd = dd.min()

    m = s.resample("ME").last()
    mret = m.pct_change().dropna()
    if len(m):
        mret.iloc[0] = m.iloc[0] / initial - 1

    out = dict(
        total_return=total, cagr=cagr, max_dd=maxdd,
        sharpe=(dret.mean() / dret.std(ddof=0) * np.sqrt(365.25)) if len(dret) > 10 and dret.std(ddof=0) > 0 else 0,
        calmar=cagr / abs(maxdd) if maxdd < 0 else np.nan,
        months=len(mret), avg_month=mret.mean(), median_month=mret.median(),
        worst_month=mret.min(), best_month=mret.max(), pct_pos_months=(mret > 0).mean(),
        final_equity=s.iloc[-1], days=days, years=years,
        monthly=mret,
    )
    if len(tr):
        w = tr[tr.pnl > 0]
        lo = tr[tr.pnl <= 0]
        gl = -lo.pnl.sum()
        out.update(
            trades=len(tr), trades_per_month=len(tr) / max(len(mret), 1),
            win_rate=len(w) / len(tr),
            profit_factor=(w.pnl.sum() / gl) if gl > 0 else np.inf,
            expectancy_r=(tr.pnl / tr.risk_cash).mean(),
            avg_bars=0,
        )
        # per-instrument contribution
        out["by_inst"] = (tr.groupby("inst")
                          .agg(n=("pnl", "size"), pnl=("pnl", "sum"),
                               wr=("pnl", lambda x: (x > 0).mean()))
                          .to_dict("index"))
    return out


def equity_frame(eq: pd.DataFrame, initial: float) -> pd.Series:
    eq = eq.copy()
    eq["ts"] = pd.to_datetime(eq.ts, utc=True)
    s = eq.set_index("ts").equity
    return s[~s.index.duplicated(keep="last")].sort_index()
