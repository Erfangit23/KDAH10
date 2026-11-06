"""
Walk-forward validation.

For each fold: optimise on the in-sample window, then trade the *next*
untouched window with the frozen parameters. The concatenated out-of-sample
equity curve is the only performance number that matters.

Also reports parameter stability (how much the winner jumps between folds) —
a strategy whose best params flip every fold has no edge, only noise.
"""
from __future__ import annotations

import os
import sys
import warnings

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
warnings.filterwarnings("ignore")

import backtest as bt
import strategies as st


def _slice(df: pd.DataFrame, a: int, b: int) -> pd.DataFrame:
    d = df.iloc[a:b].reset_index(drop=True)
    # re-seed rolling stats that would otherwise be NaN at the boundary by
    # keeping the warmup: caller passes a start index that already has history
    return d


def _run(df, sig, cost, lev, risk=0.01):
    cfg = bt.BTConfig(risk_pct=risk, cost_bps=cost, max_leverage=lev, initial_equity=10_000)
    return bt.run_backtest(df, sig, cfg)


def walk_forward(
    df: pd.DataFrame,
    strategy: str,
    grid: list[dict],
    cost: float,
    lev: float,
    train_bars: int,
    test_bars: int,
    warmup: int = 250,
    min_trades_train: int = 25,
    verbose: bool = True,
) -> dict:
    fn = st.REGISTRY[strategy]
    n = len(df)
    start = warmup
    folds = []
    oos_trades = []
    oos_equity = []
    params_history = []
    equity = 10_000.0

    while start + train_bars + test_bars <= n:
        tr_a, tr_b = start, start + train_bars
        te_a, te_b = tr_b, tr_b + test_bars

        # --- in-sample optimisation (uses only train window) ---------------
        best, best_score = None, -1e18
        for p in grid:
            try:
                sig = fn(df.iloc[:tr_b].reset_index(drop=True), **p)
            except Exception:
                continue
            _, s = _run(df.iloc[:tr_b].reset_index(drop=True), sig, cost, lev)
            if not s or s.get("trades", 0) < min_trades_train:
                continue
            if s.get("profit_factor", 0) == np.inf:
                continue
            sc = (min(s.get("sharpe", 0), 4) * 1.0 + min(s.get("profit_factor", 0), 2.5) * 2.0
                  + min(s.get("expectancy_r", 0), 0.35) * 8.0
                  + s.get("pct_pos_months", 0) * 3.0 - abs(s.get("max_dd", 0)) * 4.0)
            if sc > best_score:
                best_score, best = sc, p

        if best is None:
            start += test_bars
            continue

        # --- out-of-sample, frozen params ---------------------------------
        sig_all = fn(df.iloc[:te_b].reset_index(drop=True), **best)
        sig_test = sig_all.iloc[te_a:te_b].reset_index(drop=True)
        d_test = df.iloc[te_a:te_b].reset_index(drop=True)
        cfg = bt.BTConfig(risk_pct=0.01, cost_bps=cost, max_leverage=lev,
                          initial_equity=equity, compound=True)
        tr, s = bt.run_backtest(d_test, sig_test, cfg)
        if s and s.get("trades", 0) > 0:
            equity = s["final_equity"]
            oos_trades.append(tr)
            folds.append(dict(
                is_start=str(df.ts.iloc[tr_a])[:10], is_end=str(df.ts.iloc[tr_b-1])[:10],
                oos_start=str(d_test.ts.iloc[0])[:10], oos_end=str(d_test.ts.iloc[-1])[:10],
                params=best, is_score=best_score, oos_trades=s["trades"],
                oos_pf=s.get("profit_factor", np.nan), oos_exp=s.get("expectancy_r", np.nan),
                oos_ret=s.get("total_return", np.nan), oos_dd=s.get("max_dd", np.nan),
                oos_wr=s.get("win_rate", np.nan),
            ))
            params_history.append(best)
            eq = pd.DataFrame({"ts": d_test.ts, "equity": np.nan})
            oos_equity.append((d_test.ts, s["final_equity"], s["total_return"]))
            if verbose:
                print(f"  fold {len(folds):>2}: IS {folds[-1]['is_start']}->{folds[-1]['is_end']} "
                      f"| OOS {folds[-1]['oos_start']}->{folds[-1]['oos_end']} "
                      f"| {best} | tr={s['trades']:>3} PF={s.get('profit_factor',0):.2f} "
                      f"ret={s.get('total_return',0)*100:>6.2f}% DD={s.get('max_dd',0)*100:>6.1f}%", flush=True)
        start += test_bars

    all_tr = pd.concat(oos_trades, ignore_index=True) if oos_trades else pd.DataFrame()
    total = equity / 10_000 - 1
    summary = {
        "strategy": strategy,
        "folds": len(folds),
        "oos_total_return": total,
        "final_equity": equity,
        "oos_trades": len(all_tr),
    }
    if len(all_tr):
        w = all_tr[all_tr.pnl > 0]
        lo = all_tr[all_tr.pnl <= 0]
        gl = -lo.pnl.sum()
        summary.update(
            oos_win_rate=len(w) / len(all_tr),
            oos_pf=(w.pnl.sum() / gl) if gl > 0 else np.inf,
            oos_exp_r=all_tr.r.mean(),
        )
    # param stability: fraction of folds whose params match the modal set
    if params_history:
        keys = sorted(params_history[0].keys())
        sets = [tuple(sorted(p.items())) for p in params_history]
        modal = max(set(sets), key=sets.count)
        summary["param_stability"] = sets.count(modal) / len(sets)
        summary["modal_params"] = dict(modal)
    return {"summary": summary, "folds": pd.DataFrame(folds), "trades": all_tr}
