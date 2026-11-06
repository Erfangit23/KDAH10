"""
Strategy library. Every function is a pure signal generator:

    f(df_with_indicators, **params) -> DataFrame(entry, stop, target, tag)

`entry` is the DESIRED position direction as of that bar's CLOSE.
The engine fills at the next bar's open, so nothing here can peek ahead.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def _empty(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        {"entry": 0, "stop": np.nan, "target": np.nan, "tag": ""}, index=df.index
    )


def _hours_mask(df: pd.DataFrame, hours: tuple[int, int] | None) -> pd.Series:
    if not hours:
        return pd.Series(True, index=df.index)
    h = df.ts.dt.hour
    a, b = hours
    return (h >= a) & (h < b) if a <= b else ((h >= a) | (h < b))


# --------------------------------------------------------------------------- #
# 1. VWAP mean reversion  (range regime scalper)
# --------------------------------------------------------------------------- #
def vwap_reversion(
    df: pd.DataFrame,
    z_entry: float = 2.0,
    sl_atr: float = 1.0,
    rr: float = 1.2,
    adx_max: float = 22.0,
    hours: tuple[int, int] | None = (6, 20),
    rsi_lo: float = 32.0,
    rsi_hi: float = 68.0,
    require_vwap_target: bool = True,
) -> pd.DataFrame:
    s = _empty(df)
    dev = (df.close - df.vwap) / df.vwap_sd.replace(0, np.nan)
    hm = _hours_mask(df, hours)
    ok = (df.adx < adx_max) & hm & df.vwap_sd.notna()

    long_ = ok & (dev < -z_entry) & (df.rsi14 < rsi_lo)
    short = ok & (dev > z_entry) & (df.rsi14 > rsi_hi)

    atr = df.atr14
    s.loc[long_, "entry"] = 1
    s.loc[long_, "stop"] = df.close - sl_atr * atr
    tgt = df.vwap if require_vwap_target else df.close + rr * sl_atr * atr
    s.loc[long_, "target"] = np.maximum(tgt, df.close + 0.15 * atr)[long_]
    s.loc[long_, "tag"] = "vwap_l"

    s.loc[short, "entry"] = -1
    s.loc[short, "stop"] = df.close + sl_atr * atr
    tgt2 = df.vwap if require_vwap_target else df.close - rr * sl_atr * atr
    s.loc[short, "target"] = np.minimum(tgt2, df.close - 0.15 * atr)[short]
    s.loc[short, "tag"] = "vwap_s"
    return s


# --------------------------------------------------------------------------- #
# 2. Liquidity sweep + reclaim  (stop-hunt reversal)
# --------------------------------------------------------------------------- #
def sweep_reclaim(
    df: pd.DataFrame,
    look: int = 20,
    buf_atr: float = 0.25,
    rr: float = 2.0,
    hours: tuple[int, int] | None = None,
    vol_mult: float = 0.0,
    trend_filter: int = 0,
) -> pd.DataFrame:
    s = _empty(df)
    lo_n = df.low.rolling(look, min_periods=look).min().shift(1)
    hi_n = df.high.rolling(look, min_periods=look).max().shift(1)
    atr = df.atr14
    rng = (df.high - df.low).replace(0, np.nan)
    close_pos = (df.close - df.low) / rng
    hm = _hours_mask(df, hours)
    volok = (df.vol_ratio > vol_mult) if vol_mult > 0 else pd.Series(True, index=df.index)

    # swept the low but closed back above it, with a strong close
    long_ = hm & volok & (df.low < lo_n) & (df.close > lo_n) & (close_pos > 0.55)
    # swept the high but closed back below
    short = hm & volok & (df.high > hi_n) & (df.close < hi_n) & (close_pos < 0.45)

    if trend_filter:
        long_ &= df.close > df.ema200
        short &= df.close < df.ema200

    s.loc[long_, "entry"] = 1
    s.loc[long_, "stop"] = df.low - buf_atr * atr
    s.loc[long_, "target"] = df.close + rr * (df.close - s.loc[long_, "stop"])
    s.loc[long_, "tag"] = "sweep_l"

    s.loc[short, "entry"] = -1
    s.loc[short, "stop"] = df.high + buf_atr * atr
    s.loc[short, "target"] = df.close - rr * (s.loc[short, "stop"] - df.close)
    s.loc[short, "tag"] = "sweep_s"
    return s


# --------------------------------------------------------------------------- #
# 3. Opening-range breakout (session based)
# --------------------------------------------------------------------------- #
def orb(
    df: pd.DataFrame,
    open_hour: int = 13,
    range_min: int = 60,
    buf_atr: float = 0.15,
    rr: float = 1.8,
    stop_mode: str = "range",   # "range" | "atr"
    sl_atr: float = 1.0,
    max_hour: int = 20,
) -> pd.DataFrame:
    s = _empty(df)
    ts = df.ts
    day = ts.dt.strftime("%Y-%m-%d")
    minute = ts.dt.hour * 60 + ts.dt.minute
    start = open_hour * 60
    end = start + range_min

    in_win = (minute >= start) & (minute < end)
    g = df.assign(day=day, inwin=in_win)
    rhi = g[g.inwin].groupby("day").high.max()
    rlo = g[g.inwin].groupby("day").low.min()
    df_rhi = day.map(rhi)
    df_rlo = day.map(rlo)

    after = (minute >= end) & (minute < max_hour * 60)
    atr = df.atr14
    long_ = after & (df.close > df_rhi + buf_atr * atr)
    short = after & (df.close < df_rlo - buf_atr * atr)

    # only first breakout of the day
    long_ = long_ & ~long_.groupby(day).cumsum().gt(1)
    short = short & ~short.groupby(day).cumsum().gt(1)

    s.loc[long_, "entry"] = 1
    s.loc[long_, "stop"] = (df_rlo if stop_mode == "range" else df.close - sl_atr * atr)[long_]
    s.loc[long_, "target"] = df.close + rr * (df.close - s.loc[long_, "stop"])
    s.loc[long_, "tag"] = "orb_l"

    s.loc[short, "entry"] = -1
    s.loc[short, "stop"] = (df_rhi if stop_mode == "range" else df.close + sl_atr * atr)[short]
    s.loc[short, "target"] = df.close - rr * (s.loc[short, "stop"] - df.close)
    s.loc[short, "tag"] = "orb_s"
    return s


# --------------------------------------------------------------------------- #
# 4. Trend pullback continuation
# --------------------------------------------------------------------------- #
def trend_pullback(
    df: pd.DataFrame,
    adx_min: float = 22.0,
    rr: float = 2.0,
    sl_atr: float = 1.0,
    hours: tuple[int, int] | None = None,
    use_ema200: bool = True,
    pull_ema: int = 20,
) -> pd.DataFrame:
    s = _empty(df)
    ema_p = df[f"ema{pull_ema}"]
    atr = df.atr14
    hm = _hours_mask(df, hours)

    up = (df.ema50 > df.ema200) if use_ema200 else (df.slope50 > 0)
    dn = (df.ema50 < df.ema200) if use_ema200 else (df.slope50 < 0)
    strong = df.adx > adx_min

    touched_up = (df.low <= ema_p) & (df.close > ema_p) & (df.close > df.open)
    touched_dn = (df.high >= ema_p) & (df.close < ema_p) & (df.close < df.open)

    long_ = hm & strong & up & touched_up & (df.pdi > df.mdi)
    short = hm & strong & dn & touched_dn & (df.mdi > df.pdi)

    s.loc[long_, "entry"] = 1
    s.loc[long_, "stop"] = df.low - sl_atr * atr
    s.loc[long_, "target"] = df.close + rr * (df.close - s.loc[long_, "stop"])
    s.loc[long_, "tag"] = "pull_l"

    s.loc[short, "entry"] = -1
    s.loc[short, "stop"] = df.high + sl_atr * atr
    s.loc[short, "target"] = df.close - rr * (s.loc[short, "stop"] - df.close)
    s.loc[short, "tag"] = "pull_s"
    return s


# --------------------------------------------------------------------------- #
# 5. Donchian breakout with volatility + trend regime filter
# --------------------------------------------------------------------------- #
def donchian_break(
    df: pd.DataFrame,
    look: int = 55,
    adx_min: float = 18.0,
    vol_min: float = 0.30,
    sl_atr: float = 1.5,
    rr: float = 3.0,
    hours: tuple[int, int] | None = None,
) -> pd.DataFrame:
    s = _empty(df)
    hi = df.high.rolling(look, min_periods=look).max().shift(1)
    lo = df.low.rolling(look, min_periods=look).min().shift(1)
    atr = df.atr14
    hm = _hours_mask(df, hours)
    reg = hm & (df.adx > adx_min) & (df.vol_pct > vol_min)

    long_ = reg & (df.close > hi)
    short = reg & (df.close < lo)

    s.loc[long_, "entry"] = 1
    s.loc[long_, "stop"] = df.close - sl_atr * atr
    s.loc[long_, "target"] = df.close + rr * sl_atr * atr
    s.loc[long_, "tag"] = "dc_l"

    s.loc[short, "entry"] = -1
    s.loc[short, "stop"] = df.close + sl_atr * atr
    s.loc[short, "target"] = df.close - rr * sl_atr * atr
    s.loc[short, "tag"] = "dc_s"
    return s


# --------------------------------------------------------------------------- #
# 6. Volatility squeeze breakout
# --------------------------------------------------------------------------- #
def squeeze_break(
    df: pd.DataFrame,
    pct_max: float = 0.25,
    look: int = 50,
    rr: float = 2.0,
    sl_atr: float = 1.0,
    hours: tuple[int, int] | None = None,
) -> pd.DataFrame:
    s = _empty(df)
    w = df.bb_w
    wr = w.rolling(look, min_periods=look).apply(lambda x: (x[-1] > x[:-1]).mean(), raw=True)
    atr = df.atr14
    hm = _hours_mask(df, hours)
    squeezed = wr < pct_max
    # squeeze in the last 3 bars, now breaking out
    was_sq = squeezed.rolling(3, min_periods=1).max().astype(bool)
    long_ = hm & was_sq & (df.close > df.bb_up) & (df.close > df.open)
    short = hm & was_sq & (df.close < df.bb_dn) & (df.close < df.open)

    s.loc[long_, "entry"] = 1
    s.loc[long_, "stop"] = df.close - sl_atr * atr
    s.loc[long_, "target"] = df.close + rr * sl_atr * atr
    s.loc[long_, "tag"] = "sq_l"

    s.loc[short, "entry"] = -1
    s.loc[short, "stop"] = df.close + sl_atr * atr
    s.loc[short, "target"] = df.close - rr * sl_atr * atr
    s.loc[short, "tag"] = "sq_s"
    return s


# --------------------------------------------------------------------------- #
# 7. Momentum burst continuation (pure scalp)
# --------------------------------------------------------------------------- #
def momentum_burst(
    df: pd.DataFrame,
    range_mult: float = 1.6,
    close_pos_min: float = 0.72,
    vol_mult: float = 1.3,
    rr: float = 1.5,
    sl_atr: float = 0.9,
    hours: tuple[int, int] | None = None,
    trend_filter: bool = True,
) -> pd.DataFrame:
    s = _empty(df)
    atr = df.atr14
    rng = df.high - df.low
    cpos = (df.close - df.low) / rng.replace(0, np.nan)
    hm = _hours_mask(df, hours)
    burst = (rng > range_mult * atr) & (df.vol_ratio > vol_mult)

    long_ = hm & burst & (cpos > close_pos_min)
    short = hm & burst & (cpos < 1 - close_pos_min)
    if trend_filter:
        long_ &= df.close > df.ema200
        short &= df.close < df.ema200

    s.loc[long_, "entry"] = 1
    s.loc[long_, "stop"] = df.close - sl_atr * atr
    s.loc[long_, "target"] = df.close + rr * sl_atr * atr
    s.loc[long_, "tag"] = "burst_l"

    s.loc[short, "entry"] = -1
    s.loc[short, "stop"] = df.close + sl_atr * atr
    s.loc[short, "target"] = df.close - rr * sl_atr * atr
    s.loc[short, "tag"] = "burst_s"
    return s


# --------------------------------------------------------------------------- #
# 8. RSI-2 exhaustion reversion (overbought/oversold snap-back)
# --------------------------------------------------------------------------- #
def rsi2_reversion(
    df: pd.DataFrame,
    rsi_lo: float = 8.0,
    rsi_hi: float = 92.0,
    sl_atr: float = 1.4,
    rr: float = 1.3,
    hours: tuple[int, int] | None = None,
    trend_filter: bool = True,
) -> pd.DataFrame:
    s = _empty(df)
    atr = df.atr14
    hm = _hours_mask(df, hours)
    long_ = hm & (df.rsi2 < rsi_lo)
    short = hm & (df.rsi2 > rsi_hi)
    if trend_filter:
        long_ &= df.close > df.ema200
        short &= df.close < df.ema200

    s.loc[long_, "entry"] = 1
    s.loc[long_, "stop"] = df.close - sl_atr * atr
    s.loc[long_, "target"] = df.close + rr * sl_atr * atr
    s.loc[long_, "tag"] = "rsi2_l"

    s.loc[short, "entry"] = -1
    s.loc[short, "stop"] = df.close + sl_atr * atr
    s.loc[short, "target"] = df.close - rr * sl_atr * atr
    s.loc[short, "tag"] = "rsi2_s"
    return s


REGISTRY = {
    "vwap_reversion": vwap_reversion,
    "sweep_reclaim": sweep_reclaim,
    "orb": orb,
    "trend_pullback": trend_pullback,
    "donchian_break": donchian_break,
    "squeeze_break": squeeze_break,
    "momentum_burst": momentum_burst,
    "rsi2_reversion": rsi2_reversion,
}
