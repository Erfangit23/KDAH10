"""
Measure perpetual funding cost on the K10 BTC trades.

The backtest used spot candles + a flat 12bp cost. A real perp position also
pays/receives funding every 8h. Because the system is ~50/50 long/short, the
two sides largely cancel - this script measures the actual net drag.
"""
from __future__ import annotations

import os
import time

import numpy as np
import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
URL = "https://www.okx.com/api/v5/public/funding-rate-history"
START_MS = 1_686_000_000_000  # 2023-06-09


def fetch_funding() -> pd.DataFrame:
    rows, cursor, page = [], None, 0
    while True:
        p = {"instId": "BTC-USDT-SWAP", "limit": "100"}
        if cursor:
            p["after"] = cursor
        r = requests.get(URL, params=p, timeout=25).json()
        if r.get("code") != "0":
            print("api error", r)
            break
        d = r["data"]
        if not d:
            break
        rows += d
        cursor = d[-1]["fundingTime"]
        page += 1
        oldest = int(d[-1]["fundingTime"])
        if page % 8 == 0:
            print(f"  page {page}: {len(rows)} records, back to "
                  f"{pd.to_datetime(oldest, unit='ms')}", flush=True)
        if oldest < START_MS or len(d) < 100:
            break
        time.sleep(0.12)
    df = pd.DataFrame(rows)
    df["ts"] = pd.to_datetime(df.fundingTime.astype("int64"), unit="ms", utc=True)
    df["rate"] = df.fundingRate.astype(float)
    return df.sort_values("ts").drop_duplicates("ts").reset_index(drop=True)


def main():
    print("fetching funding history ...")
    f = fetch_funding()
    print(f"funding records: {len(f):,}  {f.ts.min():%Y-%m-%d} -> {f.ts.max():%Y-%m-%d}")
    print(f"mean rate {f.rate.mean()*100:.5f}% per 8h  "
          f"= {f.rate.mean()*3*365*100:.2f}% per year")
    print(f"positive share {100*(f.rate>0).mean():.1f}%")

    tr = pd.read_csv(os.path.join(OUT, "wf_trades_BTC.csv"))
    tr["t_in"] = pd.to_datetime(tr.t_in, utc=True)
    tr["t_out"] = pd.to_datetime(tr.t_out, utc=True)

    times = f.ts.values
    rates = f.rate.values

    def funding_in(a, b):
        i0 = np.searchsorted(times, np.datetime64(a))
        i1 = np.searchsorted(times, np.datetime64(b), side="right")
        return rates[i0:i1].sum()

    tr["fund_sum"] = [funding_in(a, b) for a, b in zip(tr.t_in, tr.t_out)]
    # long pays positive funding, short receives it
    tr["fund_cost"] = tr.fund_sum * np.where(tr.side > 0, 1.0, -1.0)
    stop_pct = (tr.entry - tr.stop).abs() / tr.entry
    # cost in R = rate x notional / risk_cash, and notional/risk_cash = 1/stop_pct
    tr["fund_R"] = tr.fund_cost / stop_pct
    tr["r_net"] = tr.r - tr.fund_R

    print()
    print("=== funding impact per trade ===")
    print(f"  mean funding sum during a trade: {tr.fund_sum.mean()*100:+.5f}%")
    print(f"  mean NET cost (after long/short offset): {tr.fund_cost.mean()*100:+.5f}%")
    print(f"  in R terms: mean {tr.fund_R.mean():+.4f}R  median {tr.fund_R.median():+.4f}R")
    print(f"  expectancy before funding: {tr.r.mean():+.4f}R")
    print(f"  expectancy after  funding: {tr.r_net.mean():+.4f}R")
    print(f"  total funding drag over {len(tr)} trades: {tr.fund_R.sum():.1f}R")

    # re-run the $1,000 / 36-month sim with net R
    t0 = tr.t_in.min()
    cut = t0 + pd.DateOffset(months=36)
    w = tr[tr.t_in < cut]
    for label, col in (("gross", "r"), ("net of funding", "r_net")):
        eq = 1000.0
        peak = 1000.0
        mdd = 0.0
        for x in w[col].values:
            eq *= 1 + x * 0.014
            peak = max(peak, eq)
            mdd = min(mdd, eq / peak - 1)
        print(f"  $1,000 @1.4% 36mo  {label:<16} final ${eq:,.0f}   maxDD {mdd*100:.1f}%")

    tr.to_csv(os.path.join(OUT, "funding_check.csv"), index=False)
    print("\nwrote out/funding_check.csv")


if __name__ == "__main__":
    main()
