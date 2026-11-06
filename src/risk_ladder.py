"""
How much risk per trade is actually safe?

For each risk level: run the real 36-month trade sequence, then bootstrap
20,000 alternative orderings of the same trades to see the drawdown
distribution and the ruin probability.
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
START = 1000.0


def path_stats(r: np.ndarray, risk: float):
    eq, peak, mdd = START, START, 0.0
    trough_i = 0
    peak_i = 0
    for i, x in enumerate(r):
        eq *= 1 + x * risk
        if eq > peak:
            peak, peak_i = eq, i
        d = eq / peak - 1
        if d < mdd:
            mdd, trough_i = d, i
    # trades needed to recover from the trough
    rec = None
    if trough_i < len(r):
        target = peak
        e = eq if trough_i == len(r) - 1 else None
        # replay from trough
        e = START
        for x in r[: trough_i + 1]:
            e *= 1 + x * risk
        for j in range(trough_i + 1, len(r)):
            e *= 1 + r[j] * risk
            if e >= target:
                rec = j - trough_i
                break
    return eq, mdd, rec


def main():
    tr = pd.read_csv(os.path.join(OUT, "wf_trades_BTC.csv"))
    tr["t_in"] = pd.to_datetime(tr.t_in, utc=True)
    tr = tr.sort_values("t_in")
    t0 = tr.t_in.min()
    w = tr[tr.t_in < t0 + pd.DateOffset(months=36)]
    r = w.r.values

    rng = np.random.default_rng(11)
    N = 20000
    samples = [rng.choice(r, size=len(r), replace=True) for _ in range(N)]

    print("risk   final$   avg/mo   realDD   trades_to_recover   MC_medianDD   MC_p5DD   P(<$500)  P(<$1000)")
    rows = []
    for risk in (0.014, 0.0175, 0.02, 0.025, 0.03, 0.04, 0.05):
        eq, mdd, rec = path_stats(r, risk)
        avg_mo = (eq / START) ** (1 / 36) - 1
        mc_final, mc_dd = [], []
        for s in samples:
            e, d, _ = path_stats(s, risk)
            mc_final.append(e)
            mc_dd.append(d)
        mc_final = np.array(mc_final)
        mc_dd = np.array(mc_dd)
        rows.append(dict(risk=risk, final=eq, avg_mo=avg_mo, dd=mdd,
                         med_dd=np.median(mc_dd), p5_dd=np.percentile(mc_dd, 5),
                         p_half=(mc_final < 500).mean(), p_loss=(mc_final < 1000).mean()))
        print("{:>5.2f}%  {:>7}  {:+6.2f}%  {:6.1f}%   {:>6}             {:6.1f}%     {:6.1f}%   {:6.2f}%   {:6.2f}%".format(
            risk * 100,
            "${:,.0f}".format(eq),
            avg_mo * 100,
            mdd * 100,
            rec if rec is not None else "never",
            np.median(mc_dd) * 100,
            np.percentile(mc_dd, 5) * 100,
            (mc_final < 500).mean() * 100,
            (mc_final < 1000).mean() * 100,
        ))

    print()
    print("=== 14 consecutive losses (actually happened) ===")
    for risk in (0.014, 0.02, 0.03, 0.04, 0.05):
        print("  risk {:.2f}%  ->  account {:.1f}%".format(risk * 100, ((1 - risk) ** 14 - 1) * 100))

    pd.DataFrame(rows).to_csv(os.path.join(OUT, "risk_ladder.csv"), index=False)


if __name__ == "__main__":
    main()
