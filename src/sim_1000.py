"""
$1,000 account — 36 month simulation on the K10 breakout system.

Two things are simulated:
  1. The ACTUAL historical sequence of walk-forward out-of-sample trades
     (every trade was produced with parameters chosen only from prior data).
  2. A bootstrap Monte Carlo over the same trade distribution, to show what
     a different ordering of the same edge would have produced.

Costs: the R multiples already include 12bp round-trip (taker + slippage).
Sizing: fixed-fractional, risk_pct of CURRENT equity, compounded per trade.
"""
from __future__ import annotations

import json
import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")

START_EQUITY = 1000.0
MONTHS = 36


def load_trades(symbol="BTC"):
    tr = pd.read_csv(os.path.join(OUT, f"wf_trades_{symbol}.csv"))
    tr["t_in"] = pd.to_datetime(tr.t_in, utc=True)
    tr["t_out"] = pd.to_datetime(tr.t_out, utc=True)
    return tr.sort_values("t_in").reset_index(drop=True)


def run_path(r: np.ndarray, risk: float, start: float = START_EQUITY):
    eq = start
    curve = []
    peak = start
    maxdd = 0.0
    for x in r:
        eq *= (1.0 + x * risk)
        peak = max(peak, eq)
        maxdd = min(maxdd, eq / peak - 1.0)
        curve.append(eq)
    return np.array(curve), maxdd


def stats_from_equity(eq_series: pd.Series, start: float):
    total = eq_series.iloc[-1] / start - 1
    months = len(eq_series)
    dd = (eq_series / eq_series.cummax() - 1).min()
    mret = eq_series.pct_change().dropna()
    mret.iloc[0] = eq_series.iloc[0] / start - 1
    return dict(
        final=float(eq_series.iloc[-1]),
        total=float(total),
        avg_month=float(mret.mean()),
        median_month=float(mret.median()),
        worst_month=float(mret.min()),
        best_month=float(mret.max()),
        pos_months=float((mret > 0).mean()),
        max_dd=float(dd),
        months=months,
    )


def main():
    tr = load_trades("BTC")
    t0 = tr.t_in.min()
    cut = t0 + pd.DateOffset(months=MONTHS)
    win = tr[tr.t_in < cut].copy()
    print(f"window: {t0:%Y-%m-%d} -> {cut:%Y-%m-%d}   trades={len(win)}")
    print(f"signals: long={int((win.side > 0).sum())} short={int((win.side < 0).sum())}")
    print(f"exit mix: {dict(win.reason.value_counts())}")
    print(f"win rate: {(win.r > 0).mean()*100:.1f}%   expectancy: {win.r.mean():+.3f}R")
    print()

    # ---- 1. actual historical path -----------------------------------------
    results = {}
    for risk in (0.0075, 0.01, 0.0125, 0.014, 0.0175):
        eq, mdd = run_path(win.r.values, risk)
        s = pd.Series(eq, index=win.t_out.values)
        monthly = s.resample("ME").last().ffill()
        monthly = pd.concat([pd.Series([START_EQUITY], index=[monthly.index[0] - pd.offsets.MonthEnd(1)]), monthly])
        st = stats_from_equity(monthly, START_EQUITY)
        st["trades"] = len(win)
        results[f"{risk*100:.2f}"] = st
        print(f"risk {risk*100:>4.2f}%  final ${st['final']:>9,.0f}  total {st['total']*100:>+6.1f}%  "
              f"avg/mo {st['avg_month']*100:>+5.2f}%  DD {st['max_dd']*100:>6.1f}%  "
              f"worst {st['worst_month']*100:>+6.1f}%  pos {st['pos_months']*100:.0f}%")

    # ---- monthly table for the recommended 1.4% -----------------------------
    risk = 0.014
    eq, _ = run_path(win.r.values, risk)
    s = pd.Series(eq, index=win.t_out.values)
    monthly = s.resample("ME").last().ffill()
    start_idx = monthly.index[0] - pd.offsets.MonthEnd(1)
    monthly = pd.concat([pd.Series([START_EQUITY], index=[start_idx]), monthly])
    mret = monthly.pct_change().dropna()

    print()
    print("=== $1,000 @ 1.4% risk — month by month ===")
    for ts, v in monthly.items():
        if ts == start_idx:
            continue
        m = mret.get(ts, np.nan)
        print(f"  {ts:%Y-%m}   ${v:>8,.0f}   {m*100:>+6.2f}%")

    # longest drawdown duration
    dd = monthly / monthly.cummax() - 1
    under = (dd < -0.01).astype(int)
    longest, cur = 0, 0
    for x in under:
        cur = cur + 1 if x else 0
        longest = max(longest, cur)

    # losing streak
    streak, best_streak = 0, 0
    for x in win.r.values:
        streak = streak + 1 if x <= 0 else 0
        best_streak = max(best_streak, streak)

    # ---- 2. Monte Carlo -----------------------------------------------------
    rng = np.random.default_rng(7)
    n_paths = 20000
    finals, dds, mdd_list = [], [], []
    r = win.r.values
    for _ in range(n_paths):
        sample = rng.choice(r, size=len(r), replace=True)
        e, dd_ = run_path(sample, risk)
        finals.append(e[-1])
        # monthly-ish drawdown on the resampled path
        mdd_list.append(dd_)
    finals = np.array(finals)
    mdd_list = np.array(mdd_list)

    print()
    print("=== Monte Carlo: 20,000 resampled 36-month paths @1.4% ===")
    for p in (5, 10, 25, 50, 75, 90, 95):
        print(f"  p{p:<2}  final ${np.percentile(finals, p):>10,.0f}   maxDD {np.percentile(mdd_list, p)*100:>6.1f}%")
    print(f"  P(final < $1,000) = {(finals < 1000).mean()*100:.1f}%")
    print(f"  P(final < $500)   = {(finals < 500).mean()*100:.1f}%")

    # ---- 3. practical viability at $1,000 ----------------------------------
    # notional = risk_cash / (stop_dist / entry)  ->  risk_cash / stop_pct
    stop_pct = (win.entry - win.stop).abs() / win.entry
    notional_pct = risk / stop_pct
    print()
    print("=== Practical sizing check at $1,000 ===")
    print(f"  stop distance: median {stop_pct.median()*100:.2f}% of price, "
          f"p10 {stop_pct.quantile(.1)*100:.2f}%, p90 {stop_pct.quantile(.9)*100:.2f}%")
    print(f"  notional as % of equity: median {notional_pct.median()*100:.0f}%, "
          f"max {notional_pct.max()*100:.0f}%  (leverage cap 1000%)")
    first = win.iloc[0]
    risk_cash = START_EQUITY * risk
    q = risk_cash / abs(first.entry - first.stop)
    print(f"  first trade: qty {q:.6f} BTC, notional ${q*first.entry:,.0f}, risk ${risk_cash:.2f}")
    print(f"  round-trip fee on that notional @12bp = ${q*first.entry*0.0012:.2f} "
          f"({q*first.entry*0.0012/START_EQUITY*100:.2f}% of equity)")

    payload = dict(
        window=dict(start=str(t0.date()), end=str(cut.date()), trades=int(len(win)),
                    win_rate=float((win.r > 0).mean()), expectancy=float(win.r.mean()),
                    longest_losing_streak=int(best_streak),
                    longest_dd_months=int(longest)),
        ladder={k: v for k, v in results.items()},
        monthly={str(k.date()): float(v) for k, v in monthly.items()},
        monthly_ret={str(k.date()): float(v) for k, v in mret.items()},
        monte_carlo=dict(
            paths=n_paths,
            p5=float(np.percentile(finals, 5)), p25=float(np.percentile(finals, 25)),
            p50=float(np.percentile(finals, 50)), p75=float(np.percentile(finals, 75)),
            p95=float(np.percentile(finals, 95)),
            p5_dd=float(np.percentile(mdd_list, 5)),
            p50_dd=float(np.percentile(mdd_list, 50)),
            prob_loss=float((finals < 1000).mean()),
            prob_halve=float((finals < 500).mean()),
        ),
    )
    with open(os.path.join(OUT, "sim_1000.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    print("\nwrote out/sim_1000.json")


if __name__ == "__main__":
    main()
