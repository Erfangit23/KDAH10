"""
Month-by-month equity report for the K10 BTC system.

Start $1,000. Risk = fixed fraction of CURRENT equity, compounded per trade.
r multiples already include 12bp round-trip cost.

Per month we report:
  - trades closed that month
  - equity at month start / month end
  - $ profit and % return for the month
  - worst intra-month drawdown (lowest equity inside the month vs month-start peak)
  - drawdown from the all-time peak at month end

Usage: python src/monthly_breakdown.py [risk_pct] [symbol]
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")

START = 1000.0


def load(symbol="BTC"):
    tr = pd.read_csv(os.path.join(OUT, f"wf_trades_{symbol}.csv"))
    tr["t_out"] = pd.to_datetime(tr.t_out, utc=True)
    tr["t_in"] = pd.to_datetime(tr.t_in, utc=True)
    return tr.sort_values("t_out").reset_index(drop=True)


def build(tr: pd.DataFrame, risk: float, months: int = 36):
    t0 = tr.t_in.min()
    cut = t0 + pd.DateOffset(months=months)
    w = tr[tr.t_in < cut].copy().reset_index(drop=True)

    eq = START
    rows = []
    for _, t in w.iterrows():
        eq *= (1.0 + t.r * risk)
        rows.append((t.t_out, eq, t.r))
    curve = pd.DataFrame(rows, columns=["t", "equity", "r"])

    # monthly close equity
    m = curve.set_index("t").equity.resample("ME").last()
    # first month is partial: its "start" is the 1000 before the first trade
    idx = pd.DatetimeIndex([m.index[0] - pd.offsets.MonthEnd(1)]) .append(m.index)
    m = pd.concat([pd.Series([START], index=idx[:1]), m])

    out = []
    peak = START
    for i in range(1, len(m)):
        ms, me = m.index[i - 1], m.index[i]
        seg = curve[(curve.t > ms) & (curve.t <= me)]
        e_start = float(m.iloc[i - 1])
        e_end = float(m.iloc[i])
        n = len(seg)
        # worst drawdown measured from the running peak *inside* the month
        if n:
            run = seg.equity.cummax().clip(lower=e_start)
            intra_dd = float((seg.equity / run - 1.0).min())
        else:
            intra_dd = 0.0
        peak = max(peak, e_end)
        dd_from_peak = e_end / peak - 1.0
        out.append(
            dict(
                month=f"{me:%Y-%m}",
                trades=n,
                start=e_start,
                end=e_end,
                pnl=e_end - e_start,
                ret=e_end / e_start - 1.0,
                intra_dd=intra_dd,
                dd_peak=dd_from_peak,
                peak=peak,
            )
        )
    return pd.DataFrame(out), curve, w


def main():
    risk = float(sys.argv[1]) / 100 if len(sys.argv) > 1 else 0.02
    symbol = sys.argv[2] if len(sys.argv) > 2 else "BTC"

    tr = load(symbol)
    tab, curve, w = build(tr, risk)

    print(f"{symbol}  |  start ${START:,.0f}  |  risk {risk*100:.1f}%/trade  |  "
          f"{len(w)} trades  |  {tab.month.iloc[0]} .. {tab.month.iloc[-1]}")
    print()
    print(f"{'month':8} {'trades':>6} {'start$':>9} {'end$':>9} {'P/L $':>9} {'ret%':>7} "
          f"{'worst DD%':>9} {'DD from peak%':>13}")
    print("-" * 82)
    for _, r in tab.iterrows():
        print(f"{r.month:8} {int(r.trades):>6} {r.start:>9,.0f} {r.end:>9,.0f} "
              f"{r.pnl:>+9,.0f} {r.ret*100:>+6.2f}% {r.intra_dd*100:>8.1f}% {r.dd_peak*100:>12.1f}%")
    print("-" * 82)

    total = tab.end.iloc[-1] / START - 1
    n_months = len(tab)
    yrs = n_months / 12
    cagr = (tab.end.iloc[-1] / START) ** (1 / yrs) - 1
    eq = curve.equity
    run_dd = (eq / eq.cummax() - 1).min()

    print(f"final equity      ${tab.end.iloc[-1]:,.0f}")
    print(f"total profit      ${tab.end.iloc[-1]-START:,.0f}   ({total*100:+.1f}%)")
    print(f"monthly average   {tab.ret.mean()*100:+.2f}%   median {tab.ret.median()*100:+.2f}%")
    print(f"CAGR              {cagr*100:+.1f}%/yr")
    print(f"positive months   {(tab.ret>0).sum()}/{n_months}  ({(tab.ret>0).mean()*100:.0f}%)")
    print(f"best / worst      {tab.ret.max()*100:+.1f}% / {tab.ret.min()*100:+.1f}%")
    print(f"max drawdown      {run_dd*100:.1f}%  (peak-to-trough, trade-by-trade)")
    print(f"worst intra-month {tab.intra_dd.min()*100:.1f}%")

    # longest time under water
    dd = eq / eq.cummax() - 1
    under = (dd < -0.01)
    longest, cur, best = 0, 0, 0
    for x in under:
        cur = cur + 1 if x else 0
        best = max(best, cur)
    print(f"longest underwater {best} trades in a row")

    tag = f"{risk*100:.1f}".replace(".", "p")
    tab.to_csv(os.path.join(OUT, f"monthly_{symbol}_{tag}.csv"), index=False)
    print(f"\nwrote out/monthly_{symbol}_{tag}.csv")


if __name__ == "__main__":
    main()
