# K10 — Demo Setup Guide

Simple English. Follow in order. Do not skip step 3.

---

## 0. What is actually ready

| Part | Status |
|---|---|
| Strategy rules, frozen and verified against the backtest | **Ready** (128/128 entries identical) |
| Backtest engine, walk-forward, Monte Carlo | **Ready** |
| Paper bot — live prices, simulated fills | **Ready, tested** |
| OKX **demo** adapter — sends real orders to the demo exchange | **Written, not yet run with your keys** |
| MT5 / MT4 | **Not supported.** Wrong tool for BTC at $1,000 |
| Real money | **Blocked on purpose** |

So: the strategy is ready. The demo plumbing is written but untested against a real
demo account — that is exactly what you are about to do. If it breaks, it breaks on
fake money.

---

## 1. Create the OKX demo account

1. Log in at **okx.com**
2. Top right, profile menu → **Demo trading** (or the "Demo" toggle)
3. You are now in the demo environment. You will see a demo balance in USDT.
   If it is empty, use **Reset demo account** to refill.

## 2. Create a DEMO API key (not a real one)

Still inside demo trading:

1. Profile icon → **API** (or "Demo trading → profile → Create demo API key")
2. Create API key. Permissions needed: **Trade** (read is enough for balance,
   but Trade is required to place orders). **Do NOT enable Withdraw.**
3. Save three values: **API key**, **Secret key**, **Passphrase** (the passphrase
   you type, not the one OKX shows).

> These keys only work in the demo environment. The bot adds the required
> `x-simulated-trading: 1` header automatically.

## 3. Set the keys as environment variables

**Git Bash (temporary, current window only):**
```bash
export OKX_API_KEY="your-key"
export OKX_API_SECRET="your-secret"
export OKX_API_PASSPHRASE="your-passphrase"
```

**Windows (permanent):**
```powershell
setx OKX_API_KEY "your-key"
setx OKX_API_SECRET "your-secret"
setx OKX_API_PASSPHRASE "your-passphrase"
```
Then close and reopen the terminal.

**Never paste the secret into a file inside the project.** `.env` files get committed
by accident. Environment variables do not.

## 4. Verify before anything else

```bash
python src/bot.py --check --equity 1000 --risk 0.02
```

Expected output:
```
symbol      BTCUSDT  (BTC-USDT-SWAP)
risk        2.00% per trade
demo balance $100,000.00
contract    0.01 BTC  lot step 0.01  min 0.01 contracts
last price  $...
LIVE SIGNAL long  stop ...,...  target ...,...
would send  1.5 contracts = 0.015000 BTC (notional $1,500, risk $20.00)
min allowed 0.01 contracts -> OK
open position on exchange: 0
```

If you see `SETUP PROBLEM`, the message tells you which piece is missing.

**Read this:** `--equity 1000` is the **simulated account size**, not your demo
balance. Your demo account may hold $100,000, but the bot will size every trade as
if you had $1,000. That is intentional — it is the only way to test the real thing.

## 5. Paper first — 7 days, no orders

```bash
python src/bot.py --symbol BTCUSDT --equity 1000 --risk 0.02 --reset
```

Leave it running. It wakes 20 seconds after every hourly close.

Watch for:
- `OPEN long qty=... stop=... target=...` — an entry
- `CLOSE long @ ... (stop|target) pnl=... R=...` — an exit
- `ERROR ...` — tell me immediately

## 6. Then demo — real orders, fake money

```bash
python src/bot.py --symbol BTCUSDT --equity 1000 --risk 0.02 --demo --reset
```

Now every entry is a real market order on the OKX demo exchange, with TP and SL
attached as algo orders. The exchange closes the trade, not the bot — so stops fire
inside the hour, exactly like the backtest assumes.

## 7. What to record

After 30 demo trades, you need these three numbers:

| Metric | Target | Where |
|---|---|---|
| Realized expectancy | **above +0.20R** | `logs/BTCUSDT_trades.csv` column `r` |
| Average cost per trade | **below 25bp** | compare fill price vs candle close |
| Slippage on entries | **below 5bp** | `fillPx` vs the signal price |

If expectancy is below +0.10R after 100 trades, stop and tell me.

---

## About 2% risk

You chose 2%. Here is what that means, measured on the real trade sequence:

| | 1.4% | **2.0%** |
|---|---|---|
| $1,000 becomes | $6,363 | **$12,167** |
| Real max drawdown | −23% | **−31%** |
| Median drawdown (20k paths) | −30% | **−41%** |
| Bad case (5th percentile) | −47% | **−60%** |
| 14 losses in a row | −18% | **−25%** |

2% is the ceiling I would accept. It is not crazy — but plan on sitting through
**−40%** at some point and continuing to place orders. If that sounds impossible,
use 1.4%.

---

## Troubleshooting

| Message | Meaning |
|---|---|
| `Missing credentials` | env vars not set in this terminal |
| `50101 APIKey does not match current environment` | you used a **real** key, or forgot demo mode |
| `51000 Parameter instId error` | wrong instrument name |
| `size 0.005 contracts below min 0.01` | account too small for this stop distance — use more equity |
| `SYNC ERROR` | network hiccup; the bot retries next hour |

---

## Files

| File | What it does |
|---|---|
| `src/bot.py` | the bot — paper and demo modes |
| `src/okx_demo.py` | OKX signing + order placement |
| `src/strategy.py` | the rules. **Do not edit** |
| `state/BTCUSDT_demo.json` | saved position, survives restart |
| `logs/BTCUSDT_trades.csv` | every closed trade with R |
