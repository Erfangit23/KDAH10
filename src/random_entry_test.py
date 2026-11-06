"""
Random-entry benchmark — the honest test of "is the edge real?"

Takes the exact same instrument, window, stop distance (2xATR14), target (4R)
and costs as the K10 system, but replaces the breakout rule with random
entries (same long/short mix). If random entries produce a similar expectancy,
the breakout rule adds nothing and the backtest was just riding BTC's drift.

Usage: python src/random_entry_test.py [n_runs]
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backtest as bt
from research_breakout import load

OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "out"))
T0, T1 = pd.Timestamp("2023-07-08", tz="UTC"), pd.Timestamp("2026-07-08", tz="UTC")


def make_signals(df: pd.DataFrame, idx: np.ndarray, sides: np.ndarray, rr: float = 4.0,
                 sl_atr: float = 2.0) -> pd.DataFrame:
    s = pd.DataFrame({"entry": 0, "stop": np.nan, "target": np.nan, "tag": ""}, index=df.index)
    c = df.close.to_numpy(float)
    a = df.atr14.to_numpy(float)
    for i, side in zip(idx, sides):
        if np.isnan(a[i]) or a[i] <= 0:
            continue
        stop = c[i] - side * sl_atr * a[i]
        risk = abs(c[i] - stop)
        s.iat[i, s.columns.get_loc("entry")] = side
        s.iat[i, s.columns.get_loc("stop")] = stop
        s.iat[i, s.columns.get_loc("target")] = c[i] + side * rr * risk
    return s


def main() -> None:
    n_runs = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    df = load("btc_h1.csv")
    df = df[(df.ts >= T0 - pd.Timedelta(days=10)) & (df.ts < T1)].reset_index(drop=True)
    print(f"window {df.ts.iloc[0]:%Y-%m-%d} -> {df.ts.iloc[-1]:%Y-%m-%d}  bars={len(df):,}")

    trades = pd.read_csv(os.path.join(OUT, "wf_trades_BTC.csv"))
    trades["t_in"] = pd.to_datetime(trades.t_in, utc=True)
    w = trades[trades.t_in < T1]
    real_exp = w.r.mean()
    real_long = (w.side > 0).mean()
    print(f"K10 real: {len(w)} trades  expectancy {real_exp:+.4f}R  long share {real_long:.2f}")

    cfg = bt.BTConfig(risk_pct=0.01, cost_bps=12.0, max_leverage=10.0,
                      initial_equity=10_000.0, compound=False)

    # entry density matched to the real system: 1 signal every ~48 bars
    p = len(w) / len(df)
    rng = np.random.default_rng(11)
    exps, ntr = [], []
    for run in range(n_runs):
        mask = rng.random(len(df)) < p
        idx = np.flatnonzero(mask)
        sides = np.where(rng.random(len(idx)) < real_long, 1, -1)
        sig = make_signals(df, idx, sides)
        _, st = bt.run_backtest(df, sig, cfg)
        if st.get("trades", 0) >= 20:
            exps.append(st["expectancy_r"])
            ntr.append(st["trades"])

    exps = np.array(exps)
    print(f"\nrandom entries: {len(exps)} valid runs, mean {np.mean(ntr):.0f} trades each")
    print(f"  expectancy  mean {exps.mean():+.4f}R   sd {exps.std():.4f}R")
    print(f"  p5 {np.percentile(exps,5):+.4f}R   p50 {np.percentile(exps,50):+.4f}R   "
          f"p95 {np.percentile(exps,95):+.4f}R")
    print(f"  best random run {exps.max():+.4f}R")
    print(f"  runs at or above K10 ({real_exp:+.4f}R): {(exps >= real_exp).sum()}/{len(exps)}")
    print(f"  runs above zero: {(exps > 0).mean()*100:.0f}%")

    # how many 36-month windows would a random run have beaten K10?
    pval = (exps >= real_exp).mean()
    print(f"\n  naive p-value of the breakout rule = {pval:.4f}")


if __name__ == "__main__":
    main()
