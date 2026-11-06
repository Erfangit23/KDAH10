# Telegram control for K10

The bot pushes every entry, exit and error to your phone, and answers commands.
Runs as a daemon thread inside the same process — no extra server, no webhook,
no public IP.

## What you get

| Event | Message |
|---|---|
| Entry | side, entry, stop, target, size, notional, leverage, **margin required**, risk $, R:R, net R after costs |
| Exit | exit price, reason (target/stop), **P&L in $ and R**, P&L on margin, equity before → after, hold time, running record |
| Error | exception, throttled to the 1st, 5th and 20th consecutive failure |
| Startup | equity, risk, venue |

## Setup — 3 minutes

**1. Create the bot**

Open Telegram, message **@BotFather**, send `/newbot`, pick a name. You get a
token like `8123456789:AAF...`. That token *is* the bot — treat it like a password.

**2. Get your chat id**

```bash
export TG_BOT_TOKEN="8123456789:AAF..."
python src/tg.py            # prints the bot's username
```

Then start the bot with only the token set:

```bash
python src/bot.py --once
```

Send your bot any message. The console prints:

```
TG: chat id is 123456789 — set TG_CHAT_ID=123456789
```

**3. Run**

```bash
export TG_CHAT_ID="123456789"
python src/bot.py --equity 1000 --risk 0.02
```

You should get a "K10 online" card within a second.

## Preview without a bot

You can see the exact message format before you ever create a token — it renders
two real trades from the walk-forward results to the console:

```bash
python src/bot.py --replay 4
python src/bot.py --replay 4 --send     # actually sends, needs the env vars
```

## Commands

| Command | What it returns |
|---|---|
| `/status` | price, open position, live P&L in $ and R, P&L on margin, distance to TP and SL, progress bar, equity |
| `/price` | last price, ATR(14), the 10-bar channel that would trigger a breakout |
| `/history [n]` | last n closed trades with R and $ |
| `/stats` | win rate, expectancy vs the +0.301R benchmark, profit factor, total R, max drawdown |
| `/pause` | stop taking **new** entries; open positions still managed |
| `/resume` | re-enable entries |
| `/risk 0.015` | change risk per trade for this run |
| `/report` | trade count and the "wait for 30" gate |
| `/help` | command list |

`/pause` is the one that matters. If you are away from the screen and something
feels wrong, pause — it stops the bot opening anything new without touching the
position already on the exchange.

## What "real time" means here, honestly

**Signals are hourly by design.** K10 reads 1-hour candles and only acts when one
closes. A notification can never arrive mid-candle, because the strategy has no
opinion mid-candle. Making it faster would change the strategy, not improve it.

**Everything else is live.** `/status` and `/price` fetch the current price on
demand, so the P&L and the distance to your stop are accurate to the second you
ask. In demo mode the exchange owns the exits, so a stop can fire between hourly
polls and the bot reports it on the next reconciliation.

If you want an alert when price gets close to TP or SL without asking, that is a
separate watcher thread — say the word and I will add it.

## Security

- **Only `TG_CHAT_ID` gets replies.** Messages from any other chat are dropped
  before they reach the handler. Nobody can `/pause` your bot by finding it.
- **The token grants full control of the bot.** Anyone with it can read your
  messages. Keep it in the environment, not in the repo.
- **The bot holds no money.** In paper mode there are no exchange keys at all.
  In demo mode the exchange keys are separate from the Telegram token, and demo
  keys cannot withdraw.
- **`/risk` is capped at 10%.** Anything above that is refused.

## Files

- `src/tg.py` — transport, message builders, command poller
- `src/bot.py` — `notify_entry` / `notify_exit` hooks and the `tg_command` router
- `state/<symbol>.json` — `paused` and the open position survive restarts
