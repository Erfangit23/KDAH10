"""
Robustness suite for the BTC+XAU breakout portfolio.

1. Cost stress (2x, 3x, 4x real costs)
2. Monte Carlo bootstrap of the trade sequence -> distribution of drawdown
3. Concentration test (remove best trades)
4. Long/short split, yearly breakdown
5. Slippage on stops (adverse fill assumption)
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from portfolio import PFConfig, run_portfolio

OUT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "out"))
COST = {"BTC": 12.0, "XAU": 3.0}
RISK = {"BTC": 0.014, "XAU": 0.014}
START, END = "2025-04-17", "2026-07-13"


def load(insts=("BTC", "XAU"), start=START, end=END):
    d = {}
    for i in insts:
        t = pd.read_csv(os.path.join(OUT, f"wf_trades_{i}.csv"), parse_dates=["t_in", "t_out"])
        t = t[(t.t_in >= pd.Timestamp(start, tz="UTC")) & (t.t_out <= pd.Timestamp(end, tz="UTC"))]
        d[i] = t
    return d


def run(tr, cost=COST, risk=RISK, maxrisk=0.06):
    return run_portfolio(tr, PFConfig(risk=risk, cost_bps=cost, max_portfolio_risk=maxrisk))


def main() -> None:
    tr = load()

    print("=== 1. COST STRESS (BTC+XAU @1.4% each) ===")
    for mult, label in [(1, "real"), (2, "2x"), (3, "3x"), (5, "5x")]:
        c = {k: v * mult for k, v in COST.items()}
        _, s = run(tr, cost=c)
        print(f"  {label:<5} BTC={c['BTC']:>5.1f}bp XAU={c['XAU']:>5.1f}bp -> "
              f"mo={s['avg_month']*100:>6.2f}%  DD={s['max_dd']*100:>6.1f}%  "
              f"PF={s['profit_factor']:>5.2f}  Sharpe={s['sharpe']:>5.2f}")

    print("\n=== 2. MONTE CARLO (1000 bootstraps of the trade sequence) ===")
    # build the per-trade R series from the portfolio run
    ct, s = run(tr)
    ct["R"] = ct.pnl / ct.risk_cash
    R = ct.sort_values("t_in").R.to_numpy()
    rng = np.random.default_rng(7)
    finals, dds = [], []
    for _ in range(2000):
        seq = rng.choice(R, size=len(R), replace=True)
        eq = np.cumprod(1 + seq * 0.014)
        finals.append(eq[-1] - 1)
        dds.append((eq / np.maximum.accumulate(eq) - 1).min())
    finals, dds = np.array(finals), np.array(dds)
    print(f"  trades={len(R)}  meanR={R.mean():.3f}  stdR={R.std():.2f}")
    print(f"  total return  p5={np.percentile(finals,5)*100:>7.1f}%  p50={np.percentile(finals,50)*100:>7.1f}%  "
          f"p95={np.percentile(finals,95)*100:>7.1f}%  P(loss)={np.mean(finals<0)*100:.1f}%")
    print(f"  max drawdown  p5={np.percentile(dds,5)*100:>7.1f}%  p50={np.percentile(dds,50)*100:>7.1f}%  "
          f"p95={np.percentile(dds,95)*100:>7.1f}%")

    print("\n=== 3. CONCENTRATION (drop the N best trades) ===")
    base = ct.pnl.sum()
    for n in (0, 1, 3, 5, 10, 20):
        drop = ct.nlargest(n, "pnl").index if n else []
        kept = ct.drop(index=drop)
        eq = (1 + kept.pnl / kept.risk_cash * 0.014).cumprod()
        print(f"  drop {n:>2} best -> total={((eq.iloc[-1]-1)*100 if len(eq) else 0):>7.1f}%  "
              f"PF={kept[kept.pnl>0].pnl.sum()/-kept[kept.pnl<=0].pnl.sum():.2f}")

    print("\n=== 4. LONG / SHORT + YEARLY ===")
    ct["side_lbl"] = np.where(ct.side == 1, "long", "short")
    print(ct.groupby(["inst", "side_lbl"]).agg(
        n=("pnl", "size"), wr=("pnl", lambda x: (x > 0).mean()),
        total=("pnl", "sum"), avgR=("R", "mean")).round(3).to_string())
    ct["year"] = pd.to_datetime(ct.t_out).dt.year
    print("\n" + ct.groupby("year").agg(
        n=("pnl", "size"), total=("pnl", "sum"), avgR=("R", "mean"),
        wr=("pnl", lambda x: (x > 0).mean())).round(3).to_string())

    print("\n=== 5. STOP SLIPPAGE (adverse fills on losing trades) ===")
    for slip_bp in (0, 5, 10, 20):
        c2 = ct.copy()
        # every stop-out loses an extra slip_bp of notional
        mask = c2.reason.str.startswith("stop")
        c2.loc[mask, "pnl"] -= slip_bp / 1e4 * c2.loc[mask, "qty"] * c2.loc[mask, "entry"]
        eq = (1 + c2.pnl / c2.risk_cash * 0.014).cumprod()
        dd = (eq / eq.cummax() - 1).min()
        print(f"  +{slip_bp:>2}bp per stop -> total={((eq.iloc[-1]-1)*100):>7.1f}%  DD={dd*100:>6.1f}%")

    print("\n=== 6. MONTHLY RETURNS ===")
    eqs = []
    for inst in ("BTC", "XAU"):
        t = tr[inst].sort_values("t_in").copy()
        t["R"] = t.pnl / t.risk_cash if "risk_cash" in t else t.r
    # rebuild monthly from portfolio equity
    eq = ct.sort_values("t_in")
    eq["cum"] = (1 + eq.pnl / eq.risk_cash * 0.014).cumprod()
    eq["m"] = pd.to_datetime(eq.t_out).dt.to_period("M")
    m = eq.groupby("m").cum.last()
    mret = m.pct_change().fillna(m.iloc[0] - 1)
    print(mret.map(lambda x: f"{x*100:>6.1f}%").to_string())
    print(f"\n  mean={mret.mean()*100:.2f}%  median={mret.median()*100:.2f}%  "
          f"min={mret.min()*100:.1f}%  max={mret.max()*100:.1f}%  pos={np.mean(mret>0)*100:.0f}%")


if __name__ == "__main__":
    main()
