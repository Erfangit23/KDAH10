"""
PRODUCTION STRATEGY — "K10 Breakout"
====================================

One rule set, two markets. Validated out-of-sample by walk-forward
(see report.html) and on a pre-optimisation holdout.

Rule
----
1. Timeframe: closed 1-hour candles (UTC).
2. Channel: highest high / lowest low of the previous N=10 completed candles.
3. Entry (on candle close):
      LONG   if close > channel_high
      SHORT  if close < channel_low
   Fill at the next candle's open (market order immediately after close).
4. Stop: entry -/+ 2.0 x ATR(14)  (ATR measured on the signal candle).
5. Target: 4R for BTC, 5R for XAU. Exit at target, stop, or nothing else.
   No trailing, no breakeven, no time stop. Adding any of them lowered the
   out-of-sample expectancy in testing.
6. One position per instrument at a time. Never pyramid, never average down.
7. Opposite signal while in a trade is IGNORED (the stop/target owns the exit).

Sizing
------
risk_cash = equity * risk_pct
qty       = risk_cash / abs(entry - stop)
Cap notional at max_leverage * equity.

This is a 2-4 day average hold momentum system, not a scalper.
The average trade holds ~50 hourly bars.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


# --------------------------------------------------------------------------- #
# Instrument specifications — frozen, do not tune per-trade
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Spec:
    symbol: str
    look: int
    sl_atr: float
    rr: float
    risk_pct: float
    cost_bps: float
    max_leverage: float


SPECS: dict[str, Spec] = {
    # crypto perp (OKX / Binance / Bybit) — 0.05% taker each side + slippage
    "BTCUSDT": Spec("BTCUSDT", look=10, sl_atr=2.0, rr=4.0,
                    risk_pct=0.014, cost_bps=12.0, max_leverage=10.0),
    # spot gold / XAUUSD — 0.30 USD spread on ~4100 + commission
    "XAUUSD": Spec("XAUUSD", look=10, sl_atr=2.0, rr=5.0,
                   risk_pct=0.014, cost_bps=3.0, max_leverage=20.0),
}


# --------------------------------------------------------------------------- #
def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df.close.shift(1)
    tr = pd.concat([df.high - df.low, (df.high - pc).abs(), (df.low - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def signal(df: pd.DataFrame, spec: Spec) -> dict | None:
    """
    Evaluate the LAST CLOSED candle. `df` must contain only completed candles,
    oldest first, and the final row must be the candle that just closed.

    Returns dict(action, stop, target, atr, ref) or None.
    """
    if len(df) < spec.look + 30:
        return None
    d = df.reset_index(drop=True)
    a = atr(d, 14)
    if np.isnan(a.iloc[-1]):
        return None

    # channel from the spec.look candles BEFORE the signal candle
    hi = d.high.iloc[-(spec.look + 1):-1].max()
    lo = d.low.iloc[-(spec.look + 1):-1].min()
    c = float(d.close.iloc[-1])
    atr_v = float(a.iloc[-1])

    if c > hi:
        stop = c - spec.sl_atr * atr_v
        return dict(action="long", ref=c, stop=stop,
                    target=c + spec.rr * (c - stop), atr=atr_v, channel=hi)
    if c < lo:
        stop = c + spec.sl_atr * atr_v
        return dict(action="short", ref=c, stop=stop,
                    target=c - spec.rr * (stop - c), atr=atr_v, channel=lo)
    return None


def position_size(equity: float, entry: float, stop: float, spec: Spec) -> float:
    dist = abs(entry - stop)
    if dist <= 0 or equity <= 0:
        return 0.0
    qty = (equity * spec.risk_pct) / dist
    max_notional = equity * spec.max_leverage
    if qty * entry > max_notional:
        qty = max_notional / entry
    return qty


def risk_reward_check(entry: float, stop: float, target: float, side: str,
                      cost_bps: float) -> dict:
    """Pre-trade sanity: R multiple net of costs, and whether the stop is sane."""
    risk = abs(entry - stop)
    reward = abs(target - entry)
    cost = cost_bps / 1e4 * entry
    net_r = (reward - cost) / (risk + cost) if (risk + cost) > 0 else 0.0
    return dict(gross_r=reward / risk if risk else 0, net_r=net_r,
                risk_pct_of_price=risk / entry * 1e4, ok=net_r > 1.2)
