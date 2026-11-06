"""Render the $1,000 / 36-month simulation as a standalone PNG for the archive."""
from __future__ import annotations

import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
IMG = os.path.join(OUT, "img")

INK = "#2C2C2A"
MUTE = "#5F5E5A"
ACC = "#185FA5"
RED = "#A32D2D"
GRID = "#EDEBE4"


def main():
    d = json.load(open(os.path.join(OUT, "sim_1000.json"), encoding="utf-8"))
    m = pd.Series({pd.Timestamp(k): v for k, v in d["monthly"].items()}).sort_index()

    fig, (a1, a2) = plt.subplots(2, 1, figsize=(10, 6.2), sharex=True,
                                 gridspec_kw={"height_ratios": [3, 1], "hspace": 0.08})

    a1.plot(m.index, m.values, color=ACC, lw=1.9)
    a1.fill_between(m.index, 1000, m.values, color=ACC, alpha=0.08)
    a1.axhline(1000, color=MUTE, lw=0.8, ls=":")
    a1.set_ylabel("Account equity ($)", color=MUTE, fontsize=9)
    a1.grid(True, color=GRID, lw=0.7)
    a1.set_axisbelow(True)
    for s in ("top", "right"):
        a1.spines[s].set_visible(False)
        a2.spines[s].set_visible(False)
    a1.spines["left"].set_color(GRID)
    a1.spines["bottom"].set_color(GRID)
    a2.spines["left"].set_color(GRID)
    a2.spines["bottom"].set_color(GRID)
    a1.tick_params(colors=MUTE, labelsize=9)
    a2.tick_params(colors=MUTE, labelsize=9)

    a1.set_title("\\$1,000 → \\$6,363 in 36 months  ·  K10 breakout, 1.4% risk, 497 trades",
                 loc="left", fontsize=12, fontweight="bold", color=INK, pad=14)

    a1.annotate(f"\\${m.iloc[-1]:,.0f}", xy=(m.index[-1], m.iloc[-1]),
                xytext=(6, 0), textcoords="offset points", color=ACC,
                fontsize=10, fontweight="bold", va="center")
    lo = m.idxmin()
    a1.annotate(f"first month\n\\${m.iloc[0]:,.0f}", xy=(lo, m.loc[lo]),
                xytext=(8, -18), textcoords="offset points", color=MUTE, fontsize=8)

    dd = m / m.cummax() - 1
    a2.fill_between(dd.index, dd.values * 100, 0, color=RED, alpha=0.25)
    a2.plot(dd.index, dd.values * 100, color=RED, lw=1)
    a2.set_ylabel("Drawdown %", color=MUTE, fontsize=9)
    a2.grid(True, color=GRID, lw=0.7)
    a2.set_axisbelow(True)
    a2.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    a2.set_ylim(min(dd.min() * 100 * 1.15, -5), 1)

    plt.tight_layout()
    p = os.path.join(IMG, "sim_1000.png")
    plt.savefig(p, dpi=170, bbox_inches="tight", facecolor="white")
    plt.close()
    print("wrote", p)


if __name__ == "__main__":
    main()
