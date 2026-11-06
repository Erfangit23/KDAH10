"""
Pure pandas/numpy indicators. No TA-Lib, no external deps.
Every function returns a Series aligned to the input index, using ONLY
information available at or before that bar (no lookahead).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


# --------------------------------------------------------------------------- #
# Basics
# --------------------------------------------------------------------------- #
def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def rma(s: pd.Series, n: int) -> pd.Series:
    """Wilder smoothing."""
    return s.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()


def true_range(h: pd.Series, l: pd.Series, c: pd.Series) -> pd.Series:
    pc = c.shift(1)
    return pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return rma(true_range(df.high, df.low, df.close), n)


def rsi(s: pd.Series, n: int = 14) -> pd.Series:
    d = s.diff()
    up = rma(d.clip(lower=0), n)
    dn = rma((-d).clip(lower=0), n)
    rs = up / dn.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(50.0)


def adx(df: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    up = df.high.diff()
    dn = -df.low.diff()
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    tr = rma(true_range(df.high, df.low, df.close), n)
    pdi = 100 * rma(pd.Series(plus_dm, index=df.index), n) / tr.replace(0, np.nan)
    mdi = 100 * rma(pd.Series(minus_dm, index=df.index), n) / tr.replace(0, np.nan)
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return pd.DataFrame({"adx": rma(dx, n), "pdi": pdi, "mdi": mdi})


def bollinger(s: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    m = sma(s, n)
    sd = s.rolling(n, min_periods=n).std(ddof=0)
    return pd.DataFrame({"mid": m, "up": m + k * sd, "dn": m - k * sd, "sd": sd, "width": (2 * k * sd) / m})


def donchian(df: pd.DataFrame, n: int = 20) -> pd.DataFrame:
    return pd.DataFrame(
        {"up": df.high.rolling(n, min_periods=n).max(), "dn": df.low.rolling(n, min_periods=n).min()}
    )


def keltner(df: pd.DataFrame, n: int = 20, k: float = 1.5) -> pd.DataFrame:
    m = ema(df.close, n)
    a = atr(df, n)
    return pd.DataFrame({"mid": m, "up": m + k * a, "dn": m - k * a})


def session_vwap(df: pd.DataFrame, tz: str = "UTC", anchor: str = "day") -> pd.Series:
    """VWAP that resets at each session anchor. Uses typical price."""
    idx = df.ts.dt.tz_convert(tz)
    key = idx.dt.strftime("%Y-%m-%d") if anchor == "day" else idx.dt.floor("h")
    tp = (df.high + df.low + df.close) / 3.0
    pv = (tp * df.volume).groupby(key).cumsum()
    vv = df.volume.groupby(key).cumsum().replace(0, np.nan)
    out = (pv / vv)
    # zero-volume fallback -> cumulative mean of typical price
    fallback = tp.groupby(key).expanding().mean().reset_index(level=0, drop=True).sort_index()
    return out.fillna(fallback)


def rolling_zscore(s: pd.Series, n: int) -> pd.Series:
    m = s.rolling(n, min_periods=n).mean()
    sd = s.rolling(n, min_periods=n).std(ddof=0).replace(0, np.nan)
    return (s - m) / sd


def pct_rank(s: pd.Series, n: int) -> pd.Series:
    """Percentile rank of current value within trailing window (0..1)."""
    return s.rolling(n, min_periods=max(10, n // 4)).apply(
        lambda x: (x[-1] > x[:-1]).mean() if len(x) > 1 else 0.5, raw=True
    )


def choppiness(df: pd.DataFrame, n: int = 14) -> pd.Series:
    tr = true_range(df.high, df.low, df.close)
    s = tr.rolling(n, min_periods=n).sum()
    rng = df.high.rolling(n, min_periods=n).max() - df.low.rolling(n, min_periods=n).min()
    return 100 * np.log10(s / rng.replace(0, np.nan)) / np.log10(n)


def swing_points(df: pd.DataFrame, left: int = 2, right: int = 2) -> pd.DataFrame:
    """
    Confirmed fractal swings. A pivot at i is only known `right` bars later,
    so the returned series is shifted forward by `right` -> no lookahead.
    """
    hi = df.high
    lo = df.low
    is_hi = (hi == hi.rolling(left + right + 1, center=True).max())
    is_lo = (lo == lo.rolling(left + right + 1, center=True).min())
    ph = hi.where(is_hi).shift(right)
    pl = lo.where(is_lo).shift(right)
    return pd.DataFrame({"swing_high": ph, "swing_low": pl})


def rolling_slope(s: pd.Series, n: int) -> pd.Series:
    """Normalised linear-regression slope over n bars (per-bar % change)."""
    x = np.arange(n, dtype=float)
    x -= x.mean()
    denom = (x ** 2).sum()

    def _f(y):
        return (x * (y - y.mean())).sum() / denom

    return s.rolling(n, min_periods=n).apply(_f, raw=True) / s


def realized_vol(close: pd.Series, n: int = 20) -> pd.Series:
    r = np.log(close).diff()
    return r.rolling(n, min_periods=n).std(ddof=0)


def vol_regime(df: pd.DataFrame, n: int = 100) -> pd.Series:
    """0..1 percentile of ATR(n) over trailing n*4 bars."""
    a = atr(df, n)
    return pct_rank(a, n * 4)


def add_all(df: pd.DataFrame) -> pd.DataFrame:
    """Attach the standard indicator block used by strategies."""
    d = df.copy()
    d["atr14"] = atr(d, 14)
    d["atr50"] = atr(d, 50)
    d["ema20"] = ema(d.close, 20)
    d["ema50"] = ema(d.close, 50)
    d["ema200"] = ema(d.close, 200)
    d["rsi14"] = rsi(d.close, 14)
    d["rsi2"] = rsi(d.close, 2)
    a = adx(d, 14)
    d["adx"] = a.adx
    d["pdi"] = a.pdi
    d["mdi"] = a.mdi
    b = bollinger(d.close, 20, 2.0)
    d["bb_up"], d["bb_dn"], d["bb_mid"], d["bb_sd"], d["bb_w"] = b.up, b.dn, b.mid, b.sd, b.width
    k = keltner(d, 20, 1.5)
    d["kc_up"], d["kc_dn"] = k.up, k.dn
    dn = donchian(d, 20)
    d["dc_up20"], d["dc_dn20"] = dn.up, dn.dn
    dn55 = donchian(d, 55)
    d["dc_up55"], d["dc_dn55"] = dn55.up, dn55.dn
    d["vwap"] = session_vwap(d)
    d["vwap_sd"] = (d.close - d.vwap).rolling(50, min_periods=20).std(ddof=0)
    d["chop"] = choppiness(d, 14)
    d["vol_pct"] = vol_regime(d, 14)
    d["slope50"] = rolling_slope(d.close, 50)
    d["vol_ma"] = d.volume.rolling(50, min_periods=10).mean()
    d["vol_ratio"] = d.volume / d.vol_ma.replace(0, np.nan)
    d["body"] = (d.close - d.open).abs()
    d["range"] = (d.high - d.low).replace(0, np.nan)
    d["upper_wick"] = d.high - d[["open", "close"]].max(axis=1)
    d["lower_wick"] = d[["open", "close"]].min(axis=1) - d.low
    return d
