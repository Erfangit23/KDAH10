"""
Build the month-by-month report: CSV already written by monthly_breakdown.py,
this adds a chart + a markdown table file.
"""
from __future__ import annotations

import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

plt.rcParams["text.parse_math"] = False  # dollar signs are currency, not mathtext

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
IMG = os.path.join(OUT, "img")

# Chinese market convention: up = red, down = green
RED, GREEN, INK, GRID = "#c0392b", "#1e8449", "#1a1a1a", "#dcdcdc"


def load(risk_tag: str, symbol="BTC"):
    return pd.read_csv(os.path.join(OUT, f"monthly_{symbol}_{risk_tag}.csv"))


def chart(tab: pd.DataFrame, risk_pct: float, symbol="BTC"):
    os.makedirs(IMG, exist_ok=True)
    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(13, 8), gridspec_kw=dict(height_ratios=[2, 1.15], hspace=0.32)
    )
    x = range(len(tab))
    ax1.plot(x, tab.end, color="#1f3a93", lw=2.2, marker="o", ms=3.2)
    ax1.fill_between(x, 1000, tab.end, color="#1f3a93", alpha=0.07)
    ax1.set_yscale("log")
    ax1.set_title(
        f"{symbol} K10 breakout  |  $1,000 start  |  {risk_pct:.1f}% risk/trade  |  "
        f"final ${tab.end.iloc[-1]:,.0f}",
        fontsize=13, fontweight="bold", color=INK, loc="left",
    )
    ax1.set_ylabel("equity (log scale, $)", color=INK)
    ticks = [v for v in (1000, 1500, 2000, 3000, 4000, 6000, 8000, 10000, 12000)
             if tab.end.min() * 0.85 <= v <= tab.end.max() * 1.15]
    ax1.set_yticks(ticks)
    ax1.set_yticklabels([f"${v:,.0f}" for v in ticks])
    ax1.minorticks_off()
    ax1.grid(alpha=0.35, ls=":", color=GRID)
    ax1.set_xticks(list(x))
    ax1.set_xticklabels([m[2:] for m in tab.month], rotation=90, fontsize=7)
    for s in ("top", "right"):
        ax1.spines[s].set_visible(False)

    colors = [RED if v > 0 else GREEN for v in tab.ret]
    ax2.bar(x, tab.ret * 100, color=colors, width=0.68)
    ax2.axhline(0, color=INK, lw=0.8)
    ax2.set_ylabel("monthly return %", color=INK)
    ax2.grid(alpha=0.3, ls=":", axis="y", color=GRID)
    ax2.set_xticks(list(x))
    ax2.set_xticklabels([m[2:] for m in tab.month], rotation=90, fontsize=7)
    for s in ("top", "right"):
        ax2.spines[s].set_visible(False)

    p = os.path.join(IMG, f"monthly_{symbol}_{risk_pct:.1f}.png")
    fig.savefig(p, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return p


def markdown(tab: pd.DataFrame, risk_pct: float, symbol="BTC", maxdd: float | None = None):
    start = tab.start.iloc[0]
    final = tab.end.iloc[-1]
    total = final / start - 1
    if maxdd is None:
        maxdd = float((tab.end / tab.end.cummax() - 1).min())
    lines = []
    lines.append(f"# {symbol} — month by month, $1,000 start, {risk_pct:.1f}% risk per trade\n")
    lines.append(
        f"Window {tab.month.iloc[0]} → {tab.month.iloc[-1]} · {int(tab.trades.sum())} trades · "
        f"final **${final:,.0f}** ({total*100:+.0f}%) · max DD **{maxdd*100:.1f}%** (trade by trade)\n"
    )
    lines.append("| Month | Trades | Start | End | P/L $ | Return | Worst DD in month | DD from peak |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for _, r in tab.iterrows():
        lines.append(
            f"| {r.month} | {int(r.trades)} | ${r.start:,.0f} | ${r.end:,.0f} | "
            f"{r.pnl:+,.0f} | {r.ret*100:+.2f}% | {r.intra_dd*100:.1f}% | {r.dd_peak*100:.1f}% |"
        )
    p = os.path.join(OUT, f"MONTHLY_{symbol}_{risk_pct:.1f}.md")
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return p


if __name__ == "__main__":
    from monthly_breakdown import build, load as load_trades

    risk = float(sys.argv[1]) if len(sys.argv) > 1 else 2.0
    symbol = sys.argv[2] if len(sys.argv) > 2 else "BTC"
    tag = f"{risk:.1f}".replace(".", "p")
    tab = load(tag, symbol)
    _, curve, _ = build(load_trades(symbol), risk / 100.0)
    eq = curve.equity
    maxdd = float((eq / eq.cummax() - 1).min())
    print(chart(tab, risk, symbol))
    print(markdown(tab, risk, symbol, maxdd))
