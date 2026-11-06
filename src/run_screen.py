"""
Broad screen: every strategy family x every dataset x a small parameter grid.
Ranks by a robustness score, not by raw return (raw return overfits instantly).
"""
from __future__ import annotations

import itertools
import os
import sys
import time
import warnings

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
warnings.filterwarnings("ignore")

import backtest as bt
import indicators as ind
import strategies as st

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.abspath(os.path.join(HERE, "..", "data"))
OUT = os.path.abspath(os.path.join(HERE, "..", "out"))
os.makedirs(OUT, exist_ok=True)

DATASETS = {
    # name          file           cost_bps  leverage
    "XAU_H1":   ("xau_h1.csv",   3.0, 20),
    "XAU_M15":  ("xau_m15.csv",  3.0, 20),
    "BTC_H1":   ("btc_h1.csv",  12.0, 10),
    "BTC_M15":  ("btc_m15.csv", 12.0, 10),
}

GRIDS: dict[str, list[dict]] = {
    "vwap_reversion": [
        dict(z_entry=z, sl_atr=sl, rr=rr, adx_max=ax)
        for z in (1.5, 2.0, 2.5)
        for sl in (1.0, 1.5)
        for rr in (0, )
        for ax in (18, 22, 26)
    ],
    "sweep_reclaim": [
        dict(look=lk, rr=rr, buf_atr=b, trend_filter=tf)
        for lk in (10, 20, 40)
        for rr in (1.5, 2.0, 3.0)
        for b in (0.2,)
        for tf in (0, 1)
    ],
    "orb": [
        dict(open_hour=oh, range_min=rm, rr=rr, stop_mode=sm)
        for oh in (7, 13)
        for rm in (30, 60)
        for rr in (1.5, 2.0, 3.0)
        for sm in ("range",)
    ],
    "trend_pullback": [
        dict(adx_min=ax, rr=rr, sl_atr=sl, use_ema200=e)
        for ax in (20, 25, 30)
        for rr in (1.5, 2.0, 3.0)
        for sl in (0.8, 1.2)
        for e in (True,)
    ],
    "donchian_break": [
        dict(look=lk, adx_min=ax, sl_atr=sl, rr=rr)
        for lk in (20, 55)
        for ax in (15, 22)
        for sl in (1.2, 1.8)
        for rr in (2.0, 3.5)
    ],
    "squeeze_break": [
        dict(pct_max=p, rr=rr, sl_atr=sl)
        for p in (0.2, 0.3)
        for rr in (1.5, 2.5)
        for sl in (1.0, 1.5)
    ],
    "momentum_burst": [
        dict(range_mult=r, rr=rr, sl_atr=sl, trend_filter=tf)
        for r in (1.4, 1.8)
        for rr in (1.0, 1.5, 2.0)
        for sl in (0.8, 1.2)
        for tf in (True,)
    ],
    "rsi2_reversion": [
        dict(rsi_lo=rl, sl_atr=sl, rr=rr)
        for rl in (5, 10)
        for sl in (1.2, 1.8)
        for rr in (1.0, 1.5)
    ],
}


def load(name: str) -> pd.DataFrame:
    f, cost, lev = DATASETS[name]
    d = pd.read_csv(os.path.join(DATA, f), parse_dates=["ts"])
    d = d.sort_values("ts").reset_index(drop=True)
    d = ind.add_all(d)
    d["_cost"] = cost
    d["_lev"] = lev
    return d


def score(s: dict) -> float:
    """Robustness-oriented ranking. Return is capped so one lucky month can't win."""
    if not s or s.get("trades", 0) < 40:
        return -1e9
    if s.get("profit_factor", 0) == np.inf:
        return -1e9
    sh = min(s.get("sharpe", 0), 4.0)
    pf = min(s.get("profit_factor", 0), 2.5)
    exp = min(s.get("expectancy_r", 0), 0.35)
    dd = abs(s.get("max_dd", 0))
    consistency = s.get("pct_pos_months", 0)
    return sh * 1.0 + pf * 2.0 + exp * 8.0 + consistency * 3.0 - dd * 4.0


def main() -> None:
    rows = []
    for ds in DATASETS:
        try:
            df = load(ds)
        except FileNotFoundError:
            print(f"skip {ds} (no file)")
            continue
        print(f"\n===== {ds}  ({len(df):,} bars, cost={df._cost.iloc[0]}bp) =====", flush=True)
        for name, grid in GRIDS.items():
            fn = st.REGISTRY[name]
            best = None
            for p in grid:
                try:
                    sig = fn(df, **p)
                except Exception as e:  # noqa: BLE001
                    print(f"   {name} {p} -> ERR {e}")
                    continue
                cfg = bt.BTConfig(
                    risk_pct=0.01, cost_bps=float(df._cost.iloc[0]),
                    max_leverage=float(df._lev.iloc[0]), initial_equity=10_000,
                )
                tr, s = bt.run_backtest(df, sig, cfg)
                if not s:
                    continue
                rec = dict(dataset=ds, strategy=name, **p, **{k: v for k, v in s.items() if k != "exit_mix"},
                           n_sig=int((sig.entry != 0).sum()), score=score(s))
                rows.append(rec)
                if best is None or rec["score"] > best["score"]:
                    best = rec
            if best:
                print(f"  {name:<16} best: trades={best.get('trades',0):>5.0f} "
                      f"PF={best.get('profit_factor',0):>5.2f} expR={best.get('expectancy_r',0):>6.3f} "
                      f"WR={best.get('win_rate',0)*100:>5.1f}% DD={best.get('max_dd',0)*100:>6.1f}% "
                      f"mo={best.get('avg_month',0)*100:>6.2f}% sharpe={best.get('sharpe',0):>5.2f} "
                      f"| {[ (k,v) for k,v in best.items() if k in GRIDS[name][0]]}", flush=True)

    res = pd.DataFrame(rows)
    res.to_csv(os.path.join(OUT, "screen_raw.csv"), index=False)
    print(f"\n\n=== TOP 25 BY SCORE ===")
    cols = ["dataset", "strategy", "trades", "win_rate", "profit_factor", "expectancy_r",
            "avg_month", "max_dd", "sharpe", "cagr", "pct_pos_months", "score"]
    top = res.sort_values("score", ascending=False).head(25)
    with pd.option_context("display.width", 250, "display.max_columns", 50):
        print(top[cols].to_string(index=False,
              formatters={"win_rate": "{:.1%}".format, "avg_month": "{:.2%}".format,
                          "max_dd": "{:.1%}".format, "cagr": "{:.1%}".format,
                          "pct_pos_months": "{:.0%}".format, "profit_factor": "{:.2f}".format,
                          "expectancy_r": "{:.3f}".format, "score": "{:.2f}".format}))


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"\nelapsed {time.time()-t0:.0f}s")
