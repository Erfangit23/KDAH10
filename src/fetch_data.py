"""
Data layer: pulls OHLCV from public endpoints (no API keys).

Sources
-------
XAUUSD proxy : Yahoo Finance GC=F (COMEX gold front month, continuous) + XAUUSD=X spot
CRYPTO       : OKX v5 public candles (history-candles for deep pagination)

All data normalised to UTC and stored as parquet-free CSV:
    ts,open,high,low,close,volume
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

import pandas as pd
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.abspath(os.path.join(HERE, "..", "data"))
os.makedirs(DATA, exist_ok=True)

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


# --------------------------------------------------------------------------- #
# Yahoo
# --------------------------------------------------------------------------- #
def fetch_yahoo(symbol: str, interval: str, rng: str) -> pd.DataFrame:
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        f"{requests.utils.quote(symbol)}?interval={interval}&range={rng}&includePrePost=false"
    )
    r = requests.get(url, headers=UA, timeout=45)
    r.raise_for_status()
    js = r.json()
    res = js["chart"]["result"][0]
    ts = res["timestamp"]
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame(
        {
            "ts": pd.to_datetime(ts, unit="s", utc=True),
            "open": q["open"],
            "high": q["high"],
            "low": q["low"],
            "close": q["close"],
            "volume": q.get("volume") or [0] * len(ts),
        }
    )
    df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0)
    df = df.dropna(subset=["open", "high", "low", "close"])
    df = df[(df.high >= df.low) & (df.close > 0)]
    df = df.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)
    return df


# --------------------------------------------------------------------------- #
# OKX
# --------------------------------------------------------------------------- #
OKX = "https://www.okx.com"
BAR = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "1H": "1H", "4H": "4H", "1D": "1D"}


def _okx_page(inst: str, bar: str, after: str | None, limit: int = 100, history: bool = True):
    ep = "/api/v5/market/history-candles" if history else "/api/v5/market/candles"
    params = {"instId": inst, "bar": bar, "limit": str(limit)}
    if after:
        params["after"] = after
    for attempt in range(6):
        try:
            r = requests.get(OKX + ep, params=params, headers=UA, timeout=25)
            js = r.json()
            if js.get("code") == "0":
                return js["data"]
        except Exception:
            pass
        time.sleep(0.35 * (attempt + 1))
    return []


def fetch_okx(inst: str, bar: str, start_ms: int, max_pages: int = 4000) -> pd.DataFrame:
    rows: list[list[str]] = []
    after = str(int(time.time() * 1000))
    pages = 0
    while pages < max_pages:
        batch = _okx_page(inst, BAR[bar], after)
        if not batch:
            break
        rows.extend(batch)
        oldest = int(batch[-1][0])
        after = str(oldest)
        pages += 1
        if oldest <= start_ms:
            break
        if pages % 40 == 0:
            print(f"    {inst} {bar}: {len(rows)} candles, reached "
                  f"{datetime.fromtimestamp(oldest/1000, timezone.utc):%Y-%m-%d}", flush=True)
        time.sleep(0.06)

    if not rows:
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])

    df = pd.DataFrame(
        [[int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])] for r in rows],
        columns=["ts", "open", "high", "low", "close", "volume"],
    )
    df["ts"] = pd.to_datetime(df.ts, unit="ms", utc=True)
    df = df[df.ts >= pd.to_datetime(start_ms, unit="ms", utc=True)]
    df = df.drop_duplicates("ts").sort_values("ts").reset_index(drop=True)
    return df


# --------------------------------------------------------------------------- #
# Quality report
# --------------------------------------------------------------------------- #
def qc(df: pd.DataFrame, name: str) -> None:
    if df.empty:
        print(f"  !! {name}: EMPTY")
        return
    span_days = (df.ts.iloc[-1] - df.ts.iloc[0]).total_seconds() / 86400
    step = df.ts.diff().dt.total_seconds().median() / 60
    gaps = (df.ts.diff().dt.total_seconds() / 60 > step * 1.6).sum()
    ret = df.close.pct_change().dropna()
    print(
        f"  {name:<22} bars={len(df):>7,}  {df.ts.iloc[0]:%Y-%m-%d} -> {df.ts.iloc[-1]:%Y-%m-%d} "
        f"({span_days:>6.0f}d)  step={step:>4.0f}m  gaps={gaps:<5}  "
        f"last={df.close.iloc[-1]:>10,.2f}  med|ret|={ret.abs().median()*1e4:>6.1f}bp"
    )


def save(df: pd.DataFrame, name: str) -> None:
    p = os.path.join(DATA, f"{name}.csv")
    df.to_csv(p, index=False)
    qc(df, name)


def main() -> None:
    print("== YAHOO ==")
    jobs = [
        ("GC=F", "1h", "730d", "xau_h1"),
        ("GC=F", "15m", "60d", "xau_m15"),
        ("GC=F", "5m", "60d", "xau_m5"),
        ("GC=F", "1d", "10y", "xau_d1"),
        ("XAUUSD=X", "1h", "730d", "xauspot_h1"),
    ]
    for sym, itv, rng, name in jobs:
        try:
            df = fetch_yahoo(sym, itv, rng)
            save(df, name)
        except Exception as e:  # noqa: BLE001
            print(f"  !! {name}: {e}")
        time.sleep(1.2)

    print("== OKX ==")
    now = int(time.time() * 1000)
    day = 86_400_000
    crypto = [
        ("BTC-USDT", "1H", 1500, "btc_h1"),
        ("BTC-USDT", "15m", 400, "btc_m15"),
        ("ETH-USDT", "1H", 1200, "eth_h1"),
        ("ETH-USDT", "15m", 400, "eth_m15"),
        ("SOL-USDT", "1H", 900, "sol_h1"),
    ]
    for inst, bar, days, name in crypto:
        try:
            print(f"  fetching {name} ({days}d)...", flush=True)
            df = fetch_okx(inst, bar, now - days * day)
            save(df, name)
        except Exception as e:  # noqa: BLE001
            print(f"  !! {name}: {e}")


if __name__ == "__main__":
    main()
