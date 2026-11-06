"""Consolidated final numbers for the report — single source of truth."""
from __future__ import annotations

import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from portfolio import PFConfig, run_portfolio

OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "out"))
COST = {"BTC": 12.0, "XAU": 3.0}


def load(insts, start=None, end=None):
    d = {}
    for i in insts:
        t = pd.read_csv(os.path.join(OUT, f"wf_trades_{i}.csv"), parse_dates=["t_in", "t_out"])
        if start:
            t = t[t.t_in >= pd.Timestamp(start, tz="UTC")]
        if end:
            t = t[t.t_out <= pd.Timestamp(end, tz="UTC")]
        d[i] = t
    return d


def row(label, s):
    if not s:
        return dict(label=label)
    return dict(
        label=label, total=s["total_return"], cagr=s["cagr"], dd=s["max_dd"],
        sharpe=s["sharpe"], mo=s["avg_month"], med=s["median_month"],
        worst=s["worst_month"], best=s["best_month"], pos=s["pct_pos_months"],
        pf=s.get("profit_factor"), wr=s.get("win_rate"), n=s.get("trades"),
        months=s["months"], final=s["final_equity"],
    )


def main():
    out = {}

    print("== BTC standalone, full OOS ==")
    btc = load(["BTC"])
    rows = []
    for r in (0.005, 0.01, 0.014, 0.018):
        _, s = run_portfolio(btc, PFConfig(risk={"BTC": r}, cost_bps=COST, max_portfolio_risk=1.0))
        rows.append(row(f"BTC @{r*100:.1f}%", s))
    out["btc_ladder"] = rows
    for r in rows:
        print(f"  {r['label']:<12} mo={r['mo']*100:>6.2f}%  med={r['med']*100:>6.2f}%  DD={r['dd']*100:>6.1f}%  "
              f"Sh={r['sharpe']:.2f}  PF={r['pf']:.2f}  n={r['n']:.0f}  +mo={r['pos']*100:.0f}%")

    print("\n== Portfolio, common OOS window 2025-04 -> 2026-07 ==")
    S, E = "2025-04-17", "2026-07-13"
    rows2 = []
    for label, insts in [("BTC only", ["BTC"]), ("BTC + XAU", ["BTC", "XAU"])]:
        tr = load(insts, S, E)
        for r in (1.0, 1.4):
            _, s = run_portfolio(tr, PFConfig(risk={k: r / 100 for k in tr}, cost_bps=COST,
                                              max_portfolio_risk=0.06))
            rows2.append(row(f"{label} @{r:.1f}%", s))
    out["portfolio"] = rows2
    for r in rows2:
        print(f"  {r['label']:<18} tot={r['total']*100:>7.1f}%  mo={r['mo']*100:>6.2f}%  med={r['med']*100:>6.2f}%  "
              f"DD={r['dd']*100:>6.1f}%  Sh={r['sharpe']:.2f}  PF={r['pf']:.2f}  n={r['n']:.0f}")

    print("\n== Risk ladder on BTC+XAU (what 5%/mo actually costs) ==")
    tr = load(["BTC", "XAU"], S, E)
    lad = []
    for r in (0.5, 0.75, 1.0, 1.25, 1.4, 1.75):
        _, s = run_portfolio(tr, PFConfig(risk={k: r / 100 for k in tr}, cost_bps=COST,
                                          max_portfolio_risk=0.09))
        lad.append(row(f"{r:.2f}%", s))
    out["ladder"] = lad
    for r in lad:
        print(f"  risk {r['label']:<6} -> {r['mo']*100:>6.2f}%/mo  DD {r['dd']*100:>6.1f}%  "
              f"Sh {r['sharpe']:.2f}  total {r['total']*100:>7.1f}%")

    # save monthly series of the recommended config
    _, s = run_portfolio(tr, PFConfig(risk={"BTC": .014, "XAU": .014}, cost_bps=COST,
                                      max_portfolio_risk=0.06))
    m = s["monthly"]
    out["monthly"] = {str(k): float(v) for k, v in m.items()}
    out["recommended"] = row("BTC+XAU @1.4%", s)
    print("\n== recommended config ==")
    print({k: (round(v, 4) if isinstance(v, float) else v) for k, v in out["recommended"].items() if k != "monthly"})

    with open(os.path.join(OUT, "final_numbers.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2, default=float)
    print("\nwrote out/final_numbers.json")


if __name__ == "__main__":
    main()
