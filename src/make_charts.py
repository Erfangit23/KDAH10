"""Generate all charts for the report (light theme, print quality)."""
from __future__ import annotations

import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from portfolio import PFConfig, run_portfolio

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.abspath(os.path.join(HERE, "..", "out"))
IMG = os.path.abspath(os.path.join(HERE, "..", "out", "img"))
os.makedirs(IMG, exist_ok=True)

INK = "#16202b"
MUTE = "#6b7a8c"
RED = "#c0392b"
GREEN = "#1e8449"
ACC = "#1f4e79"
GRID = "#e3e8ee"

plt.rcParams.update({
    "figure.facecolor": "white", "axes.facecolor": "white",
    "axes.edgecolor": GRID, "axes.labelcolor": INK, "text.color": INK,
    "xtick.color": MUTE, "ytick.color": MUTE, "grid.color": GRID,
    "font.family": "DejaVu Sans", "font.size": 10,
    "axes.spines.top": False, "axes.spines.right": False,
})

COST = {"BTC": 12.0, "XAU": 3.0}


def load(insts, start=None, end=None):
    d = {}
    for i in insts:
        t = pd.read_csv(os.path.join(OUT, f"wf_trades_{i}.csv"), parse_dates=["t_in", "t_out"])
        if start:
            t = t[t.t_in >= pd.Timestamp(start, tz="UTC")]
        if end:
            t = t[t.t_out <= pd.Timestamp(end, tz="UTC")]
        d[i] = t
    return d


def equity_from_trades(ct, initial=10_000.0, risk=0.014):
    c = ct.sort_values("t_in").copy()
    c["pnl_s"] = c.pnl / c.risk_cash * risk * 0 + 0  # placeholder
    c["mult"] = 1 + c.pnl / c.risk_cash * risk
    c["eq"] = initial * c.mult.cumprod()
    return c.set_index("t_out")["eq"]


def daily_equity(ct, initial=10_000.0, risk=0.014):
    """Apply each trade's PnL on its exit date, then forward-fill daily."""
    c = ct.sort_values("t_out").copy()
    c["mult"] = 1 + c.pnl / c.risk_cash * risk
    c["ts"] = pd.to_datetime(c.t_out, utc=True).dt.tz_localize(None).dt.normalize()
    c["eq"] = initial * c.mult.cumprod()
    s = c.set_index("ts")["eq"]
    s = s[~s.index.duplicated(keep="last")]
    idx = pd.date_range(s.index.min(), s.index.max(), freq="D")
    return s.reindex(idx).ffill()


def chart_equity():
    tr = load(["BTC", "XAU"], "2025-04-17", "2026-07-13")
    ct, s = run_portfolio(tr, PFConfig(risk={"BTC": .014, "XAU": .014}, cost_bps=COST, max_portfolio_risk=.06))
    eq = daily_equity(ct)
    btc_ct, _ = run_portfolio(load(["BTC"]), PFConfig(risk={"BTC": .014}, cost_bps=COST, max_portfolio_risk=1.0))
    btc_eq = daily_equity(btc_ct)

    fig, (a1, a2) = plt.subplots(2, 1, figsize=(11, 6.6), sharex=True,
                                 gridspec_kw={"height_ratios": [3, 1], "hspace": 0.09})
    a1.plot(btc_eq.index, btc_eq.values, color=MUTE, lw=1.4, ls="--", label="BTC only")
    a1.plot(eq.index, eq.values, color=ACC, lw=2.0, label="BTC + XAU (recommended)")
    a1.fill_between(eq.index, 10_000, eq.values, color=ACC, alpha=0.06)
    a1.set_yscale("log")
    a1.set_ylabel("Equity  ($10k start, log)")
    a1.axhline(10_000, color=MUTE, lw=0.8, ls=":")
    a1.grid(True, alpha=.5, lw=.6)
    a1.legend(loc="upper left", frameon=False, fontsize=9.5)
    a1.set_title("Out-of-sample equity — every trade walk-forward validated", loc="left",
                 fontsize=12.5, fontweight="bold", color=INK, pad=12)
    dd = eq / eq.cummax() - 1
    a2.fill_between(dd.index, dd.values * 100, 0, color=RED, alpha=.25, step="post")
    a2.plot(dd.index, dd.values * 100, color=RED, lw=1.2, drawstyle="steps-post")
    a2.set_ylabel("Drawdown %")
    a2.set_ylim(min(dd.min() * 100 * 1.15, -5), 2)
    a2.grid(True, alpha=.5, lw=.6)
    a2.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    plt.tight_layout()
    p = os.path.join(IMG, "equity.png")
    plt.savefig(p, dpi=170, bbox_inches="tight"); plt.close()
    return p, s


def chart_scalp_postmortem():
    """Expectancy vs transaction cost, by timeframe. The core finding."""
    sys.path.insert(0, HERE)
    import indicators as ind, backtest as bt
    from research_breakout import breakout_signal

    specs = [
        ("XAU 5m", "xau_m5.csv", 10, 1.5, 4.0),
        ("XAU 15m", "xau_m15.csv", 40, 1.5, 3.0),
        ("BTC 15m", "btc_m15.csv", 40, 2.0, 3.0),
        ("BTC 1h", "btc_h1.csv", 10, 2.0, 4.0),
        ("XAU 1h", "xau_h1.csv", 10, 2.0, 5.0),
    ]
    costs = [0, 1, 2, 3, 4, 6, 8, 10, 12, 15, 20]
    fig, ax = plt.subplots(figsize=(9.2, 5.2))
    colors = ["#c0392b", "#e67e22", "#8e44ad", "#1f4e79", "#16a085"]
    for (label, f, lk, sl, rr), c in zip(specs, colors):
        d = pd.read_csv(os.path.join(HERE, "..", "data", f), parse_dates=["ts"]).sort_values("ts").reset_index(drop=True)
        d = ind.add_all(d)
        sig = breakout_signal(d, look=lk, sl_atr=sl, rr=rr)
        ys = []
        for cb in costs:
            tr, s = bt.run_backtest(d, sig, bt.BTConfig(risk_pct=.01, cost_bps=cb, max_leverage=10))
            ys.append(s.get("expectancy_r", np.nan))
        ax.plot(costs, ys, marker="o", ms=3.5, lw=1.8, color=c, label=label)
    ax.axhline(0, color=INK, lw=1)
    ax.axvspan(8, 15, color=RED, alpha=.08)
    ax.text(11.4, ax.get_ylim()[1] * .82, "retail taker\ncost zone", ha="center",
            fontsize=8.5, color=RED, fontweight="bold")
    ax.set_xlabel("round-trip transaction cost (basis points)")
    ax.set_ylabel("expectancy per trade (R)")
    ax.set_title("Why scalping dies: the edge is smaller than the fee", loc="left",
                 fontsize=12.5, fontweight="bold", pad=12)
    ax.grid(True, alpha=.5, lw=.6)
    ax.legend(frameon=False, fontsize=9, loc="lower left")
    plt.tight_layout()
    p = os.path.join(IMG, "scalp.png")
    plt.savefig(p, dpi=170, bbox_inches="tight"); plt.close()
    return p


def chart_monthly():
    tr = load(["BTC", "XAU"], "2025-04-17", "2026-07-13")
    ct, _ = run_portfolio(tr, PFConfig(risk={"BTC": .014, "XAU": .014}, cost_bps=COST, max_portfolio_risk=.06))
    c = ct.sort_values("t_in").copy()
    c["mult"] = 1 + c.pnl / c.risk_cash * .014
    c["eq"] = 10_000 * c.mult.cumprod()
    c["m"] = pd.to_datetime(c.t_out).dt.to_period("M")
    m = c.groupby("m").eq.last()
    mr = m.pct_change()
    mr.iloc[0] = m.iloc[0] / 10_000 - 1

    df = pd.DataFrame({"y": [p.year for p in mr.index], "m": [p.month for p in mr.index], "v": mr.values})
    piv = df.pivot_table(index="y", columns="m", values="v", aggfunc="first")
    fig, ax = plt.subplots(figsize=(11, 2.5))
    data = piv.values
    vmax = np.nanmax(np.abs(data))
    im = ax.imshow(data, cmap="RdYlGn", vmin=-vmax, vmax=vmax, aspect="auto")
    ax.set_xticks(range(12), ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], fontsize=8.5)
    ax.set_yticks(range(len(piv.index)), [str(i) for i in piv.index], fontsize=9)
    for i in range(data.shape[0]):
        for j in range(data.shape[1]):
            if not np.isnan(data[i, j]):
                ax.text(j, i, f"{data[i,j]*100:.0f}", ha="center", va="center",
                        fontsize=8.5, color="white" if abs(data[i, j]) > vmax * .55 else INK, fontweight="bold")
    ax.set_title("Monthly returns, %  (OOS)", loc="left", fontsize=11, fontweight="bold", pad=10)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.tick_params(length=0)
    plt.tight_layout()
    p = os.path.join(IMG, "monthly.png")
    plt.savefig(p, dpi=170, bbox_inches="tight"); plt.close()
    return p


def chart_screen():
    """Strategy family comparison from the broad screen."""
    f = os.path.join(OUT, "screen_raw.csv")
    if not os.path.exists(f):
        return None
    d = pd.read_csv(f)
    agg = (d.groupby("strategy")
           .agg(best_pf=("profit_factor", "max"), med_exp=("expectancy_r", "median"),
                n=("expectancy_r", "size"))
           .sort_values("med_exp"))
    fig, ax = plt.subplots(figsize=(9.2, 4.2))
    cols = [RED if v < 0 else GREEN for v in agg.med_exp]
    ax.barh(agg.index, agg.med_exp, color=cols, alpha=.85, height=.62)
    ax.axvline(0, color=INK, lw=1)
    ax.set_xlabel("median expectancy across all configs and instruments (R)")
    ax.set_title("Broad screen: 8 strategy families x 4 datasets", loc="left",
                 fontsize=12, fontweight="bold", pad=12)
    ax.grid(True, axis="x", alpha=.5, lw=.6)
    for i, v in enumerate(agg.med_exp):
        ax.text(v + (0.004 if v >= 0 else -0.004), i, f"{v:+.3f}", va="center",
                ha="left" if v >= 0 else "right", fontsize=8.5, color=INK)
    plt.tight_layout()
    p = os.path.join(IMG, "screen.png")
    plt.savefig(p, dpi=170, bbox_inches="tight"); plt.close()
    return p


if __name__ == "__main__":
    p1, s = chart_equity()
    print("equity", p1, {k: round(v, 3) for k, v in s.items() if isinstance(v, (int, float))})
    print("scalp", chart_scalp_postmortem())
    print("monthly", chart_monthly())
    print("screen", chart_screen())
