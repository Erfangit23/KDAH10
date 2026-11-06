"""
Walk-forward validation of the breakout system on all four instruments.
Optimise on 6 months, trade the next 4 months frozen, roll forward.
Reports the only number that matters: stitched out-of-sample performance.
"""
from __future__ import annotations

import itertools
import os
import sys
import warnings

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
warnings.filterwarnings("ignore")

import backtest as bt
from research_breakout import breakout_signal, load, UNIVERSE
from walkforward import walk_forward

OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "out"))
os.makedirs(OUT, exist_ok=True)

GRID = [
    dict(look=lk, adx_min=ax, sl_atr=sl, rr=rr)
    for lk in (10, 20, 30, 55)
    for ax in (0, 15, 22)
    for sl in (1.5, 2.0)
    for rr in (3.0, 4.0, 5.0)
]

# instrument -> (train_bars, test_bars)
SPLIT = {
    "BTC": (6500, 3200),
    "ETH": (6000, 3000),
    "SOL": (6000, 3000),
    "XAU": (4500, 2200),
}


def main() -> None:
    all_rows = []
    for inst, (f, cost, lev) in UNIVERSE.items():
        df = load(f)
        if inst not in SPLIT:
            continue
        tr_b, te_b = SPLIT[inst]
        print(f"\n{'='*100}\n{inst}: {len(df):,} bars, train={tr_b} test={te_b}", flush=True)
        res = walk_forward(df, "breakout", GRID, cost, lev, tr_b, te_b, warmup=300, verbose=True)
        s = res["summary"]
        print(f"  --> OOS total={s['oos_total_return']*100:,.1f}%  folds={s['folds']}  "
              f"trades={s['oos_trades']}  PF={s.get('oos_pf', float('nan')):.2f}  "
              f"expR={s.get('oos_exp_r', float('nan')):.3f}  "
              f"param_stability={s.get('param_stability', float('nan')):.0%}")
        s["inst"] = inst
        all_rows.append(s)
        res["trades"].to_csv(os.path.join(OUT, f"wf_trades_{inst}.csv"), index=False)
        res["folds"].to_csv(os.path.join(OUT, f"wf_folds_{inst}.csv"), index=False)

    print("\n\n=== WALK-FORWARD SUMMARY ===")
    print(pd.DataFrame(all_rows)[["inst", "folds", "oos_trades", "oos_total_return",
                                  "oos_pf", "oos_exp_r", "param_stability"]].to_string(index=False))


if __name__ == "__main__":
    # register the breakout generator under a name walk_forward can find
    import strategies as st
    st.REGISTRY["breakout"] = breakout_signal
    main()
