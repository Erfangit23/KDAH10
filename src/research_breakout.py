"""
Breakout research: the only family that survived the broad screen.

Tests exit engineering (fixed target vs ATR trail vs hybrid), regime filters,
and entry geometry on H1 data for BTC / ETH / SOL / XAU.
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
import indicators as ind

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.abspath(os.path.join(HERE, "..", "data"))
OUT = os.path.abspath(os.path.join(HERE, "..", "out"))
os.makedirs(OUT, exist_ok=True)

UNIVERSE = {
    "BTC": ("btc_h1.csv", 12.0, 10),
    "ETH": ("eth_h1.csv", 12.0, 10),
    "SOL": ("sol_h1.csv", 15.0, 10),
    "XAU": ("xau_h1.csv", 3.0, 20),
}


def breakout_signal(
    df: pd.DataFrame,
    look: int = 20,
    adx_min: float = 0.0,
    vol_min: float = 0.0,
    sl_atr: float = 1.5,
    rr: float = 0.0,
    trend_ema: int = 0,
    confirm: int = 0,
) -> pd.DataFrame:
    """
    Donchian breakout. `rr`=0 -> no fixed target (pure trail).
    `confirm`>0 requires N consecutive closes beyond the channel.
    """
    s = pd.DataFrame({"entry": 0, "stop": np.nan, "target": np.nan, "tag": ""}, index=df.index)
    hi = df.high.rolling(look, min_periods=look).max().shift(1)
    lo = df.low.rolling(look, min_periods=look).min().shift(1)
    atr = df.atr14

    reg = pd.Series(True, index=df.index)
    if adx_min:
        reg &= df.adx > adx_min
    if vol_min:
        reg &= df.vol_pct > vol_min

    long_ = reg & (df.close > hi)
    short = reg & (df.close < lo)

    if confirm:
        long_ = long_ & long_.rolling(confirm, min_periods=confirm).sum().eq(confirm)
        short = short & short.rolling(confirm, min_periods=confirm).sum().eq(confirm)

    if trend_ema:
        e = df[f"ema{trend_ema}"]
        long_ &= df.close > e
        short &= df.close < e

    s.loc[long_, "entry"] = 1
    s.loc[long_, "stop"] = df.close - sl_atr * atr
    s.loc[long_, "target"] = df.close + rr * sl_atr * atr if rr else np.nan
    s.loc[long_, "tag"] = "bo_l"

    s.loc[short, "entry"] = -1
    s.loc[short, "stop"] = df.close + sl_atr * atr
    s.loc[short, "target"] = df.close - rr * sl_atr * atr if rr else np.nan
    s.loc[short, "tag"] = "bo_s"
    return s


def load(f: str) -> pd.DataFrame:
    d = pd.read_csv(os.path.join(DATA, f), parse_dates=["ts"]).sort_values("ts").reset_index(drop=True)
    return ind.add_all(d)


def score(s: dict) -> float:
    if not s or s.get("trades", 0) < 60:
        return -1e9
    if s.get("profit_factor", 0) == np.inf:
        return -1e9
    return (min(s.get("sharpe", 0), 4) * 1.2 + min(s.get("profit_factor", 0), 2.5) * 2.0
            + min(s.get("expectancy_r", 0), 0.4) * 8.0 + s.get("pct_pos_months", 0) * 3.0
            - abs(s.get("max_dd", 0)) * 3.5)


def main() -> None:
    rows = []
    for name, (f, cost, lev) in UNIVERSE.items():
        try:
            df = load(f)
        except FileNotFoundError:
            continue
        print(f"\n===== {name}  {len(df):,} bars  {df.ts.iloc[0]:%Y-%m-%d}->{df.ts.iloc[-1]:%Y-%m-%d} =====", flush=True)
        best = None
        for look, adx_min, vol_min, sl_atr, rr, trail, trend_ema, confirm in itertools.product(
            (10, 20, 30, 55), (0, 15, 22), (0, 0.3), (1.0, 1.5, 2.0), (0, 2.5, 4.0),
            (0, 2.5, 3.5), (0, 200), (0,)
        ):
            if rr and trail:
                continue
            sig = breakout_signal(df, look=look, adx_min=adx_min, vol_min=vol_min,
                                  sl_atr=sl_atr, rr=rr, trend_ema=trend_ema, confirm=confirm)
            cfg = bt.BTConfig(risk_pct=0.01, cost_bps=cost, max_leverage=lev,
                              initial_equity=10_000, trail_atr_mult=trail)
            tr, s = bt.run_backtest(df, sig, cfg)
            if not s:
                continue
            rec = dict(inst=name, look=look, adx_min=adx_min, vol_min=vol_min, sl_atr=sl_atr,
                       rr=rr, trail=trail, trend_ema=trend_ema,
                       **{k: v for k, v in s.items() if k != "exit_mix"}, score=score(s))
            rows.append(rec)
            if best is None or rec["score"] > best["score"]:
                best = rec
        if best:
            print(f"  BEST look={best['look']} adx={best['adx_min']} vol={best['vol_min']} "
                  f"sl={best['sl_atr']} rr={best['rr']} trail={best['trail']} ema={best['trend_ema']}")
            print(f"       trades={best['trades']:.0f} WR={best['win_rate']*100:.1f}% "
                  f"PF={best['profit_factor']:.2f} expR={best['expectancy_r']:.3f} "
                  f"mo={best['avg_month']*100:.2f}% DD={best['max_dd']*100:.1f}% "
                  f"Sharpe={best['sharpe']:.2f} CAGR={best['cagr']*100:.0f}%", flush=True)

    res = pd.DataFrame(rows)
    res.to_csv(os.path.join(OUT, "breakout_grid.csv"), index=False)
    print("\n=== top 15 overall ===")
    cols = ["inst", "look", "adx_min", "vol_min", "sl_atr", "rr", "trail", "trend_ema",
            "trades", "win_rate", "profit_factor", "expectancy_r", "avg_month", "max_dd", "sharpe", "score"]
    t = res.sort_values("score", ascending=False).head(15)
    with pd.option_context("display.width", 250, "display.max_columns", 60):
        print(t[cols].to_string(index=False, formatters={
            "win_rate": "{:.1%}".format, "avg_month": "{:.2%}".format, "max_dd": "{:.1%}".format,
            "profit_factor": "{:.2f}".format, "expectancy_r": "{:.3f}".format,
            "sharpe": "{:.2f}".format, "score": "{:.2f}".format}))


if __name__ == "__main__":
    main()
