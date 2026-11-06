"""
Event-driven backtester with pessimistic intrabar assumptions.

Execution model
---------------
1. Signal is evaluated on the CLOSE of bar t (all inputs are causal).
2. Entry fills at the OPEN of bar t+1  -> zero lookahead.
3. Inside each bar the stop is checked BEFORE the target. If a bar's range
   contains both, we book the LOSS. This is deliberately conservative:
   it removes the single biggest source of fake backtest profits.
4. Gap-through-stop fills at the bar open, not at the stop price.
5. Costs: `cost_bps` charged on notional at entry (round-trip, taker both
   sides + slippage). Sizing uses risk-per-trade, so costs are inside the R.
6. Position size = risk_$ / stop_distance, capped by max_leverage.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


# --------------------------------------------------------------------------- #
@dataclass
class Trade:
    i_in: int
    i_out: int
    t_in: pd.Timestamp
    t_out: pd.Timestamp
    side: int
    entry: float
    exit: float
    stop: float
    target: float
    qty: float
    pnl: float
    r: float
    reason: str
    mae: float = 0.0
    mfe: float = 0.0
    bars: int = 0
    tag: str = ""


@dataclass
class BTConfig:
    risk_pct: float = 0.01        # fraction of equity risked per trade
    cost_bps: float = 4.0         # round-trip cost in basis points of notional
    max_leverage: float = 20.0
    initial_equity: float = 10_000.0
    compound: bool = True
    max_bars_hold: int = 0        # 0 = no time stop
    daily_loss_stop: float = 0.0  # fraction of equity, 0 = off
    max_trades_per_day: int = 0   # 0 = unlimited
    breakeven_at_r: float = 0.0   # move stop to entry after this many R
    trail_atr_mult: float = 0.0   # trail stop at N*ATR behind close
    allow_same_bar_reentry: bool = False


# --------------------------------------------------------------------------- #
def run_backtest(
    df: pd.DataFrame,
    signal: pd.DataFrame,
    cfg: BTConfig,
    atr_col: str = "atr14",
) -> tuple[pd.DataFrame, dict]:
    """
    signal columns (all aligned to df.index):
        entry   : +1 long, -1 short, 0 none   (evaluated at bar close)
        stop    : absolute stop price
        target  : absolute take-profit price  (NaN -> exit only on stop/trail/time)
    """
    o = df.open.to_numpy(float)
    h = df.high.to_numpy(float)
    l = df.low.to_numpy(float)
    c = df.close.to_numpy(float)
    ts = df.ts.to_numpy()
    atr = df[atr_col].to_numpy(float) if atr_col in df else np.full(len(df), np.nan)

    ent = signal["entry"].fillna(0).to_numpy(int)
    slp = signal["stop"].to_numpy(float)
    tpp = signal["target"].to_numpy(float)

    n = len(df)
    equity = cfg.initial_equity
    peak = equity
    trades: list[Trade] = []
    curve = np.full(n, np.nan)
    curve[0] = equity

    pos = 0
    entry = stop = target = qty = 0.0
    i_in = 0
    mae = mfe = 0.0
    day_key = pd.to_datetime(ts).tz_convert("UTC").strftime("%Y-%m-%d") if df.ts.dt.tz is not None else pd.to_datetime(ts).strftime("%Y-%m-%d")
    day_start_equity = equity
    cur_day = day_key[0]
    day_trades = 0
    blocked_today = False

    for i in range(1, n):
        # ---- new day bookkeeping ------------------------------------------
        if day_key[i] != cur_day:
            cur_day = day_key[i]
            day_start_equity = equity
            day_trades = 0
            blocked_today = False

        # ---- manage open position on THIS bar -----------------------------
        if pos != 0:
            hit_stop = False
            hit_tp = False
            exit_px = np.nan
            reason = ""

            if pos == 1:
                if l[i] <= stop:
                    hit_stop = True
                    exit_px = min(o[i], stop)          # gap-aware
                elif not np.isnan(target) and h[i] >= target:
                    hit_tp = True
                    exit_px = max(o[i], target) if o[i] > target else target
            else:
                if h[i] >= stop:
                    hit_stop = True
                    exit_px = max(o[i], stop)
                elif not np.isnan(target) and l[i] <= target:
                    hit_tp = True
                    exit_px = min(o[i], target) if o[i] < target else target

            # pessimistic: if both levels were touched, the stop wins
            if hit_stop and not np.isnan(target):
                if (pos == 1 and h[i] >= target) or (pos == -1 and l[i] <= target):
                    exit_px = min(o[i], stop) if pos == 1 else max(o[i], stop)
                    reason = "stop(both-touched)"
                else:
                    reason = "stop"
            elif hit_tp:
                reason = "target"

            # time stop
            if not reason and cfg.max_bars_hold and (i - i_in) >= cfg.max_bars_hold:
                exit_px = c[i]
                reason = "time"

            if reason:
                gross = (exit_px - entry) * pos * qty
                cost = cfg.cost_bps / 1e4 * qty * entry
                pnl = gross - cost
                equity += pnl
                r = pnl / (cfg.risk_pct * (equity - pnl)) if cfg.risk_pct else 0.0
                trades.append(
                    Trade(i_in, i, pd.Timestamp(ts[i_in]), pd.Timestamp(ts[i]), pos, entry,
                          exit_px, stop, target, qty, pnl, r, reason, mae, mfe,
                          i - i_in, signal.get("tag", pd.Series("", index=df.index)).iloc[i_in])
                )
                pos = 0
                peak = max(peak, equity)
            else:
                # track excursions
                if pos == 1:
                    mfe = max(mfe, (h[i] - entry) / max(entry - stop, 1e-12))
                    mae = min(mae, (l[i] - entry) / max(entry - stop, 1e-12))
                else:
                    mfe = max(mfe, (entry - l[i]) / max(stop - entry, 1e-12))
                    mae = min(mae, (entry - h[i]) / max(stop - entry, 1e-12))

                # breakeven / trailing (bar close based -> no intrabar peeking)
                if cfg.breakeven_at_r and mfe >= cfg.breakeven_at_r:
                    stop = max(stop, entry) if pos == 1 else min(stop, entry)
                if cfg.trail_atr_mult and not np.isnan(atr[i]):
                    if pos == 1:
                        stop = max(stop, c[i] - cfg.trail_atr_mult * atr[i])
                    else:
                        stop = min(stop, c[i] + cfg.trail_atr_mult * atr[i])

        # ---- entry --------------------------------------------------------
        if pos == 0 and i >= 1 and not blocked_today:
            s = ent[i - 1]                     # signal from previous close
            if s != 0 and not np.isnan(slp[i - 1]):
                if cfg.max_trades_per_day and day_trades >= cfg.max_trades_per_day:
                    pass
                else:
                    px = o[i]
                    stop_px = slp[i - 1]
                    dist = abs(px - stop_px)
                    if dist > 1e-9:
                        risk_cash = cfg.risk_pct * equity
                        q = risk_cash / dist
                        # leverage cap on notional
                        q = min(q, cfg.max_leverage * equity / px)
                        if q > 0:
                            pos = s
                            entry = px
                            stop = stop_px
                            target = tpp[i - 1] if not np.isnan(tpp[i - 1]) else np.nan
                            qty = q
                            i_in = i
                            mae = mfe = 0.0
                            day_trades += 1

        curve[i] = equity

        # ---- daily kill switch -------------------------------------------
        if cfg.daily_loss_stop:
            if (equity - day_start_equity) / day_start_equity <= -cfg.daily_loss_stop:
                blocked_today = True
                if pos != 0:                    # flatten
                    exit_px = c[i]
                    gross = (exit_px - entry) * pos * qty
                    cost = cfg.cost_bps / 1e4 * qty * entry
                    pnl = gross - cost
                    equity += pnl
                    trades.append(Trade(i_in, i, pd.Timestamp(ts[i_in]), pd.Timestamp(ts[i]), pos,
                                        entry, exit_px, stop, target, qty, pnl,
                                        pnl / (cfg.risk_pct * (equity - pnl)) if cfg.risk_pct else 0,
                                        "daily-stop", mae, mfe, i - i_in))
                    pos = 0
                    curve[i] = equity

    tdf = pd.DataFrame([t.__dict__ for t in trades])
    eq = pd.DataFrame({"ts": df.ts, "equity": curve}).ffill()
    stats = compute_stats(eq, tdf, df, cfg)
    return tdf, stats


# --------------------------------------------------------------------------- #
def compute_stats(eq: pd.DataFrame, tr: pd.DataFrame, df: pd.DataFrame, cfg: BTConfig) -> dict:
    e = eq.equity.to_numpy(float)
    if len(e) < 3:
        return {}
    start, end = e[0], e[-1]
    total = end / start - 1

    ts = pd.to_datetime(eq.ts)
    days = max((ts.iloc[-1] - ts.iloc[0]).total_seconds() / 86400, 1)
    years = days / 365.25
    cagr = (end / start) ** (1 / years) - 1 if years > 0 and end > 0 else -1

    # ---- daily-resampled risk metrics (the only honest way to annualise) ----
    eqs = pd.Series(e, index=ts).resample("1D").last().dropna()
    dret = eqs.pct_change().dropna()
    dret = dret[dret.abs() > 1e-12]
    if len(dret) > 10 and dret.std(ddof=0) > 0:
        sharpe = dret.mean() / dret.std(ddof=0) * np.sqrt(365.25)
        downside = dret[dret < 0]
        sortino = (dret.mean() / downside.std(ddof=0) * np.sqrt(365.25)
                   if len(downside) > 5 and downside.std(ddof=0) > 0 else 0.0)
    else:
        sharpe = sortino = 0.0

    run_max = np.maximum.accumulate(e)
    dd = e / run_max - 1
    maxdd = dd.min()

    # monthly returns
    ms = pd.Series(e, index=ts).resample("ME").last()
    mret = ms.pct_change().dropna()
    mret.iloc[0] = ms.iloc[0] / start - 1

    out = {
        "total_return": total,
        "cagr": cagr,
        "max_dd": maxdd,
        "calmar": (cagr / abs(maxdd)) if maxdd < 0 else np.nan,
        "sharpe": sharpe,
        "sortino": sortino,
        "months": len(mret),
        "avg_month": mret.mean(),
        "median_month": mret.median(),
        "worst_month": mret.min(),
        "best_month": mret.max(),
        "pct_pos_months": (mret > 0).mean(),
        "final_equity": end,
        "days": days,
    }

    if len(tr):
        w = tr[tr.pnl > 0]
        lo = tr[tr.pnl <= 0]
        gp = w.pnl.sum()
        gl = -lo.pnl.sum()
        out.update(
            trades=len(tr),
            trades_per_month=len(tr) / max(len(mret), 1),
            win_rate=len(w) / len(tr),
            avg_win=w.pnl.mean() if len(w) else 0,
            avg_loss=lo.pnl.mean() if len(lo) else 0,
            profit_factor=(gp / gl) if gl > 0 else np.inf,
            expectancy_r=tr.r.mean(),
            avg_r=tr.r.mean(),
            median_r=tr.r.median(),
            avg_bars=tr.bars.mean(),
            max_consec_loss=_max_consec(tr.pnl <= 0),
            long_share=(tr.side == 1).mean(),
            exit_mix=tr.reason.value_counts(normalize=True).round(3).to_dict(),
        )
    return out


def _max_consec(mask: pd.Series) -> int:
    best = cur = 0
    for v in mask:
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


def fmt_stats(s: dict) -> str:
    if not s:
        return "  (no stats)"
    keys = [
        ("total_return", "%"), ("cagr", "%"), ("avg_month", "%"), ("median_month", "%"),
        ("worst_month", "%"), ("best_month", "%"), ("pct_pos_months", "%"),
        ("max_dd", "%"), ("sharpe", "f"), ("sortino", "f"), ("calmar", "f"),
        ("trades", "d"), ("trades_per_month", "f"), ("win_rate", "%"),
        ("profit_factor", "f"), ("expectancy_r", "f"), ("max_consec_loss", "d"),
        ("final_equity", "$"),
    ]
    out = []
    for k, t in keys:
        if k not in s or s[k] is None:
            continue
        v = s[k]
        if isinstance(v, float) and (np.isnan(v) or np.isinf(v)):
            txt = "inf" if np.isinf(v) else "n/a"
        elif t == "%":
            txt = f"{v*100:,.1f}%"
        elif t == "$":
            txt = f"${v:,.0f}"
        elif t == "d":
            txt = f"{v:,.0f}"
        else:
            txt = f"{v:,.2f}"
        out.append(f"{k}={txt}")
    return "  " + "  ".join(out)
