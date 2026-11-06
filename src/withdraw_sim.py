"""
Withdrawal simulation — "I take some out every month and leave the rest".

The engine trades trade-by-trade; at every month end we take cash out and the
remaining equity carries forward (risk is a % of equity, so position size
shrinks automatically after a withdrawal).

Policies tested:
  none            — pure compounding (reference)
  profit-100      — withdraw the whole month's profit, capital stays ~$1,000
  profit-50       — withdraw half the month's profit
  fixed-$50/75/100— withdraw a fixed dollar amount every month
  pct-3 / pct-5   — withdraw that % of equity every month

Then a Monte Carlo over the same trades, because a withdrawal plan that
survives the average path can still die on a bad early sequence.

Usage: python src/withdraw_sim.py [risk_pct]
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
    tr["t_in"] = pd.to_datetime(tr.t_in, utc=True)
    tr["t_out"] = pd.to_datetime(tr.t_out, utc=True)
    t0 = tr.t_in.min()
    return tr[tr.t_in < t0 + pd.DateOffset(months=36)].sort_values("t_out").reset_index(drop=True)


def simulate(r: np.ndarray, months: np.ndarray, risk: float, policy: str,
             param: float = 0.0, start: float = START):
    """Returns (final_equity, total_withdrawn, min_equity, monthly_withdrawals)."""
    eq = start
    withdrawn = 0.0
    mn = start
    take: list[float] = []
    cur_month = months[0]
    month_start_eq = start
    for x, m in zip(r, months):
        if m != cur_month:
            # settle the month that just closed
            profit = eq - month_start_eq
            if policy == "none":
                amt = 0.0
            elif policy == "profit-100":
                amt = max(0.0, profit)
            elif policy == "profit-50":
                amt = max(0.0, profit) * 0.5
            elif policy == "fixed":
                amt = min(param, max(0.0, eq))
            elif policy == "pct":
                amt = eq * param
            else:
                amt = 0.0
            eq -= amt
            withdrawn += amt
            take.append(amt)
            cur_month = m
            month_start_eq = eq
        eq *= 1.0 + x * risk
        mn = min(mn, eq)
    # final partial month
    profit = eq - month_start_eq
    if policy == "profit-100":
        amt = max(0.0, profit)
    elif policy == "profit-50":
        amt = max(0.0, profit) * 0.5
    elif policy == "fixed":
        amt = min(param, max(0.0, eq))
    elif policy == "pct":
        amt = eq * param
    else:
        amt = 0.0
    eq -= amt
    withdrawn += amt
    take.append(amt)
    return eq, withdrawn, mn, np.array(take)


def main() -> None:
    risk = float(sys.argv[1]) / 100 if len(sys.argv) > 1 else 0.02
    tr = load("BTC")
    months = tr.t_out.dt.to_period("M").astype(str).to_numpy()
    r = tr.r.to_numpy()

    policies = [
        ("none", "none", 0.0, "هیچ برداشتی — همه می‌ماند"),
        ("profit-100", "profit-100", 0.0, "کل سود ماه برداشت"),
        ("profit-50", "profit-50", 0.0, "نصف سود ماه برداشت"),
        ("fixed", "fixed", 25.0, "برداشت ثابت ۲۵ دلار"),
        ("fixed", "fixed", 50.0, "برداشت ثابت ۵۰ دلار"),
        ("fixed", "fixed", 75.0, "برداشت ثابت ۷۵ دلار"),
        ("fixed", "fixed", 100.0, "برداشت ثابت ۱۰۰ دلار"),
        ("pct", "pct", 0.03, "برداشت ۳٪ سرمایه هر ماه"),
        ("pct", "pct", 0.05, "برداشت ۵٪ سرمایه هر ماه"),
    ]

    print(f"BTC | ${START:,.0f} | risk {risk*100:.1f}% | {len(tr)} trades | 36 months")
    print(f"{'policy':<34} {'withdrawn':>10} {'final':>10} {'total':>10} {'min eq':>9} {'avg/mo':>8}")
    print("-" * 86)
    rows = []
    for pol, kind, param, label in policies:
        eq, wd, mn, take = simulate(r, months, risk, kind, param)
        rows.append(dict(policy=label, withdrawn=wd, final=eq, total=wd + eq - START,
                         min_eq=mn, avg_mo=wd / len(take)))
        print(f"{label:<34} {wd:>10,.0f} {eq:>10,.0f} {wd+eq-START:>10,.0f} {mn:>9,.0f} {wd/len(take):>8,.1f}")

    # ---- Monte Carlo for the two realistic policies ------------------------
    rng = np.random.default_rng(21)
    n = 20000
    print("\n=== Monte Carlo (20,000 resampled paths) ===")
    for kind, param, label in [("fixed", 50.0, "$50/mo"), ("pct", 0.03, "3%/mo"),
                               ("profit-50", 0.0, "half profit")]:
        wds, fins, mins, bust = [], [], [], 0
        for _ in range(n):
            s = rng.choice(r, size=len(r), replace=True)
            eq, wd, mn, _ = simulate(s, months, risk, kind, param)
            wds.append(wd)
            fins.append(eq)
            mins.append(mn)
            if mn < 150:
                bust += 1
        wds, fins, mins = map(np.array, (wds, fins, mins))
        print(f"\n  {label}")
        for p in (5, 25, 50, 75, 95):
            print(f"    p{p:<2} withdrawn ${np.percentile(wds,p):>7,.0f}   final ${np.percentile(fins,p):>7,.0f}")
        print(f"    P(equity ever < $150) = {bust/n*100:.2f}%")
        print(f"    P(total withdrawn < $1,000) = {(wds<1000).mean()*100:.1f}%")

    pd.DataFrame(rows).to_csv(os.path.join(OUT, f"withdraw_{int(risk*100)}pct.csv"), index=False)
    print(f"\nwrote out/withdraw_{int(risk*100)}pct.csv")


if __name__ == "__main__":
    main()
