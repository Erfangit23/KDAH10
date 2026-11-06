"""
Does the bot really need to be online every hour?

Simulates missed ticks by dropping entries at random and re-running the
$1,000 / 36-month account at 2% risk. If skipping entries barely hurts,
cron hosting is fine. If it destroys the result, always-on matters.
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
START = 1000.0
RISK = 0.02


def run(r: np.ndarray):
    eq, peak, mdd = START, START, 0.0
    for x in r:
        eq *= 1 + x * RISK
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    return eq, mdd


def main():
    tr = pd.read_csv(os.path.join(OUT, "wf_trades_BTC.csv"))
    tr["t_in"] = pd.to_datetime(tr.t_in, utc=True)
    tr = tr.sort_values("t_in")
    t0 = tr.t_in.min()
    w = tr[tr.t_in < t0 + pd.DateOffset(months=36)]
    r = w.r.values
    print(f"baseline: {len(r)} trades, expectancy {r.mean():+.3f}R\n")

    base_eq, base_dd = run(r)
    print(f"no misses            final ${base_eq:>9,.0f}   maxDD {base_dd*100:>6.1f}%")

    rng = np.random.default_rng(3)
    N = 400
    print("\nmissed entries    median final      p10        p90     median DD   P(worse than half)")
    for p in (0.05, 0.10, 0.20, 0.30, 0.50):
        finals, dds = [], []
        for _ in range(N):
            keep = rng.random(len(r)) > p
            e, d = run(r[keep])
            finals.append(e)
            dds.append(d)
        finals = np.array(finals)
        print(f"   {p*100:>3.0f}%          ${np.median(finals):>9,.0f}   ${np.percentile(finals,10):>8,.0f}  "
              f"${np.percentile(finals,90):>8,.0f}     {np.median(dds)*100:>5.1f}%        "
              f"{(finals < base_eq/2).mean()*100:>5.1f}%")

    # how bad is a single missed trade, on average?
    print("\nsingle missed trade costs, on average, %.3fR of expectancy" % r.mean())


if __name__ == "__main__":
    main()
