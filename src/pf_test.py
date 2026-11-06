"""
Portfolio construction on walk-forward OUT-OF-SAMPLE trades only.
Nothing here has seen the optimisation window.
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from portfolio import PFConfig, run_portfolio

OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "out"))
COST = {"BTC": 12.0, "ETH": 12.0, "SOL": 15.0, "XAU": 3.0}

INSTS = ["BTC", "ETH", "SOL", "XAU"]


def load(insts, start=None, end=None) -> dict:
    d = {}
    for i in insts:
        p = os.path.join(OUT, f"wf_trades_{i}.csv")
        if not os.path.exists(p):
            continue
        t = pd.read_csv(p, parse_dates=["t_in", "t_out"])
        if start:
            t = t[t.t_in >= pd.Timestamp(start, tz="UTC")]
        if end:
            t = t[t.t_out <= pd.Timestamp(end, tz="UTC")]
        if len(t):
            d[i] = t
    return d


def show(label, stats):
    if not stats:
        print(f"{label:<42} (no trades)")
        return
    print(f"{label:<42} tot={stats['total_return']*100:>8.1f}%  CAGR={stats['cagr']*100:>7.1f}%  "
          f"mo={stats['avg_month']*100:>6.2f}%  med={stats['median_month']*100:>6.2f}%  "
          f"worst={stats['worst_month']*100:>6.1f}%  DD={stats['max_dd']*100:>6.1f}%  "
          f"Sh={stats['sharpe']:>5.2f}  PF={stats.get('profit_factor',0):>5.2f}  "
          f"n={stats.get('trades',0):>4.0f}  +mo={stats['pct_pos_months']*100:>3.0f}%")


def main() -> None:
    print("### BTC standalone, full OOS window (2023-07 -> 2026-10, 3.3y)\n")
    btc = load(["BTC"])
    for r in (0.005, 0.01, 0.014, 0.018):
        _, s = run_portfolio(btc, PFConfig(risk={"BTC": r}, cost_bps=COST, max_portfolio_risk=1.0))
        show(f"BTC only  risk={r*100:.1f}%/trade", s)

    print("\n### Common OOS window for all four (2025-04-17 -> 2026-07-13)\n")
    START, END = "2025-04-17", "2026-07-13"
    combos = {
        "BTC only": ["BTC"],
        "BTC+XAU": ["BTC", "XAU"],
        "BTC+ETH+SOL": ["BTC", "ETH", "SOL"],
        "all four": INSTS,
        "XAU only": ["XAU"],
    }
    for label, insts in combos.items():
        tr = load(insts, START, END)
        n = max(len(tr), 1)
        risk = {k: 1.4 / 100 / 1.0 for k in tr}          # 1.4% each, capped by portfolio risk
        _, s = run_portfolio(tr, PFConfig(risk=risk, cost_bps=COST, max_portfolio_risk=0.06))
        show(f"{label}  @1.4% each", s)

    print("\n### Risk-scaling sweep on the four-instrument portfolio\n")
    tr = load(INSTS, START, END)
    for r in (0.5, 0.75, 1.0, 1.25, 1.5, 2.0):
        risk = {k: r / 100 for k in tr}
        _, s = run_portfolio(tr, PFConfig(risk=risk, cost_bps=COST, max_portfolio_risk=0.08))
        show(f"all four  risk={r:.2f}%/trade", s)

    print("\n### Correlation of monthly returns (OOS, common window)\n")
    tr = load(INSTS, START, END)
    mret = {}
    for k, t in tr.items():
        p = t.copy()
        p["m"] = pd.to_datetime(p.t_out).dt.to_period("M")
        g = p.groupby("m").pnl.sum()
        mret[k] = g
    M = pd.DataFrame(mret).fillna(0)
    # normalise by equity-relative risk to compare shape
    print((M / M.abs().max()).corr().round(2).to_string())


if __name__ == "__main__":
    main()
