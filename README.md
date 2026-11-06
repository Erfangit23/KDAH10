# K10 — BTC 1H breakout system

A rule-based momentum system for BTC/USDT perpetuals, plus the paper/demo bot,
backtester and Telegram notifier that run it.

**One rule set. No indicators to tune. No discretion.**

## The rule

1. **Timeframe:** closed 1-hour candles (UTC).
2. **Channel:** highest high / lowest low of the previous 10 completed candles.
3. **Entry on candle close:** long if `close > channel_high`, short if `close < channel_low`. Filled at the next candle's open.
4. **Stop:** entry ∓ 2.0 × ATR(14).
5. **Target:** 4R. Exit at target, at stop, or nothing else — no trailing, no breakeven, no time stop.
6. **One position at a time.** Never pyramid, never average down. Opposite signals are ignored while a trade is open.
7. **Sizing:** risk a fixed % of *current* equity per trade, compounded.

Average hold ≈ 2 days. About 14 trades per month.

## Measured results

Walk-forward, out-of-sample, 9 folds, costs included (12 bp round-trip):

| | |
|---|---|
| Window | Jul 2023 → Jul 2026 |
| Trades | 497 |
| Win rate | 28.2% |
| Avg win / avg loss | +3.90R / −1.11R |
| Expectancy | **+0.30R** |
| $1,000 @ 1.4% risk | $6,363 (max DD −23.0%) |
| $1,000 @ 2.0% risk | $12,167 (max DD −31.4%) |
| BTC buy & hold, same window | $2,092 (max DD −53.7%) |

Random-entry control (same stop, target, costs, long/short mix, 120 runs):
expectancy −0.008R, only 2/120 runs beat the real system (p ≈ 0.017). The edge
comes from the entry rule, not from the asymmetric payoff.

**This is not a promise.** 72% of trades lose, the longest losing streak in the
sample was 14, and a 35–40% drawdown is a normal event, not a tail case. Read
[`STRATEGY_FULL_FA.md`](STRATEGY_FULL_FA.md) before risking money.

## Quick start

```bash
pip install -r requirements.txt

# paper mode, one evaluation of the last closed candle
python src/bot.py --symbol BTCUSDT --equity 1000 --risk 0.02 --once

# continuous paper loop (no exchange account needed)
python src/bot.py --symbol BTCUSDT --equity 1000 --risk 0.02

# OKX demo account (needs demo API keys, no KYC)
export OKX_API_KEY=... OKX_API_SECRET=... OKX_API_PASSPHRASE=...
python src/bot.py --symbol BTCUSDT --equity 1000 --risk 0.02 --demo

# Hyperliquid demo — no KYC at all
python src/hl_demo.py --new-wallet
```

Other commands: `--check` (validate keys), `--report` (P/L summary),
`--replay N` (rebuild state from the last N closed trades), `--reset`.

## Telegram

Set `TG_BOT_TOKEN` and `TG_CHAT_ID` and the bot pushes entries, exits, TP/SL,
margin, P/L and running history. Commands (`/status`, `/history`, `/pause`,
`/resume`) are accepted only from `TG_CHAT_ID`. See [`TELEGRAM.md`](TELEGRAM.md).

## Deployment

- [`RAILWAY_SETUP.md`](RAILWAY_SETUP.md) — Docker deploy with a persistent volume at `/data`. This is the recommended path.
- [`HOSTING.md`](HOSTING.md) — alternatives, including GitHub Actions cron and why it costs ~0.06R per tick in delay.

The image is env-driven: `SYMBOL`, `EQUITY`, `RISK`, `EXCHANGE`, `MODE`,
`K10_STATE_DIR`, `K10_LOG_DIR`, plus the exchange and Telegram credentials.
A redeploy never resets state.

## Layout

```
src/strategy.py      frozen spec + signal + sizing  (single source of truth)
src/backtest.py      pessimistic engine: next-bar fills, stop before target
src/bot.py           live/paper/demo loop, state, CLI
src/okx_demo.py      OKX demo adapter (HMAC, algo TP/SL)
src/hl_demo.py       Hyperliquid adapter (EIP-712, no KYC)
src/tg.py            notifier + command server
src/monthly_breakdown.py   month-by-month equity report
src/withdraw_sim.py        withdrawal-policy simulation
src/random_entry_test.py   the null hypothesis test
```

`data/*.csv`, `out/*.csv` and `out/img/` are gitignored — regenerate with
`src/fetch_data.py` and the research scripts.

## Disclaimer

Educational and research code. Perpetual futures with leverage can lose more
than the account balance. Nothing here is financial advice. Run it on a demo
account first and compare live expectancy against +0.30R before funding it.
