# K10 Breakout — Operations Spec

Frozen 2026-11-05. Do not tune these parameters without re-running `src/wf_run.py`.

---

## 1. Instrument specs

| | BTC-USDT-SWAP | XAUUSD |
|---|---|---|
| Channel lookback | 10 | 10 |
| Stop | 2.0 × ATR(14) | 2.0 × ATR(14) |
| Target | 4R | 5R |
| Risk per trade | 1.4% of equity | 1.4% of equity |
| Assumed round-trip cost | 12 bp | 3 bp |
| Max leverage | 10× | 20× |
| Timeframe | 1H close | 1H close |

**Portfolio cap:** 6% total open risk, max 4 concurrent positions.

---

## 2. Entry checklist (every hour, :00:20)

```
[ ] 1. Pull the last 300 CLOSED 1H candles. Drop any candle whose open_time + 1h > now.
[ ] 2. Is there an open position?
        YES -> check stop/target against the completed candle's high/low. Exit if hit. STOP.
        NO  -> continue.
[ ] 3. channel_high = max(high[-11:-1])   channel_low = min(low[-11:-1])
[ ] 4. close > channel_high -> LONG
       close < channel_low  -> SHORT
       else -> no trade. STOP.
[ ] 5. stop   = close -/+ 2.0 * ATR14
       target = close +/- R_mult * (entry - stop)
[ ] 6. qty = (equity * 0.014) / |entry - stop|, capped at 10x equity notional
[ ] 7. Pre-trade check: net R after costs must be > 1.2. Skip otherwise.
[ ] 8. Submit market entry + stop + target as OCO at the venue.
```

Step 8 matters: **the stop lives at the exchange, not in the bot.** If the VPS dies, the position
is still protected.

---

## 3. Never do these

- Never widen a stop.
- Never add to a losing position.
- Never take a signal from an unclosed candle.
- Never trade two correlated crypto pairs simultaneously (BTC + ETH breakout = one bet, twice the size).
- Never override a signal because "it looks extended". The system's edge is precisely that it buys
  things that look extended.
- Never run this with money you need within 12 months.

---

## 4. Risk ladder

| Risk/trade | Expected month | Expected max DD | Suitability |
|---|---|---|---|
| 0.5% | 2.6% | 8% | learning / small account |
| 0.75% | 3.9% | 12% | conservative |
| **1.0%** | **5.2%** | **16%** | **recommended start** |
| **1.4%** | **7.6%** | **22%** | **recommended target** |
| 1.75% | 9.5% | 27% | aggressive |

Numbers are from the 15-month out-of-sample window and are optimistic. The 3.3-year BTC-only record
gives 4.8%/month at 1.4% risk. **Plan on 3–5%, not 7.6%.**

---

## 5. Kill switches

| Trigger | Action |
|---|---|
| Equity −15% from peak | Halve risk per trade |
| Equity −25% from peak | Stop trading. Re-run walk-forward on fresh data. |
| 25 consecutive losers | Stop. At 26% win rate this is a ~0.04% event — suspect a bug. |
| Rolling 3-month expectancy < 0 | Drop to paper until it recovers or you re-validate. |
| Realised slippage > 15 bp on BTC | Stop. The edge does not survive that. |
| ATR percentile < 20 for 30 days | Stand down. The system needs volatility to pay 4R. |

---

## 6. Go-live gate

1. Run paper mode for **30 trades minimum**.
2. Compare realised fill cost to the 12 bp assumption. Log every fill.
3. Start live at **0.5%** risk for the first 50 trades regardless of the table above.
4. Reconcile weekly: live expectancy must stay within ±0.10R of 0.28R.
5. Only scale to 1.4% after 100 live trades with expectancy inside that band.

---

## 7. Health metrics to watch monthly

| Metric | Healthy | Investigate |
|---|---|---|
| Expectancy | 0.20 – 0.35 R | < 0.10 R |
| Win rate | 24 – 32% | < 20% or > 40% (the latter means targets are being cut) |
| Trades/month | 12 – 22 per instrument | < 6 (volatility collapse) |
| Avg hold | 35 – 70 bars | < 15 (you are scalping by accident) |
| Cost as % of gross | < 12% | > 20% |

---

## 8. Files

```
src/strategy.py      production rules + sizing   <- the source of truth
src/bot.py           paper/live execution loop
src/backtest.py      pessimistic simulation engine
src/walkforward.py   rolling OOS validation
src/portfolio.py     multi-asset capital allocation
src/robustness.py    cost stress + Monte Carlo
report.html          full research note
state/<sym>.json     live position state (restart-safe)
logs/<sym>.log       decision log
```

---

## 9. Re-validation cadence

Run `python src/wf_run.py` **quarterly**. If BTC out-of-sample expectancy drops below +0.10R across
the two most recent folds, retire the system. Trend-following edges decay slowly and visibly — you
will see it in expectancy long before you see it in your account balance.
