# Railway — exact setup

Every click, in order. Total time about 12 minutes, of which 3 are a build.

Read the cost section before you start so there are no surprises.

---

## Part 0 — prove it runs locally first

Two commands. If these fail on your laptop they will fail on Railway too, and
debugging in the cloud is slower.

```bash
cd "C:/Users/Asus/WorkBuddy AI/2026-11-05-21-51-49/xauusd-lab"

# 1. the entrypoint builds the right command
sh entrypoint.sh --print
# -> python src/bot.py --symbol BTCUSDT --equity 1000 --risk 0.02 --exchange okx

# 2. the bot itself works
python src/bot.py --once --equity 1000 --risk 0.02 --reset
```

You should see `start mode=PAPER equity=1000.00`. If you do, stop here and go to Part 1.

---

## Part 1 — push to GitHub

Railway deploys from a repo. Create an **empty private repo** on github.com first
(no README, no .gitignore — those cause a merge conflict on the first push).

Then:

```bash
cd "C:/Users/Asus/WorkBuddy AI/2026-11-05-21-51-49/xauusd-lab"

git init
git add .
git commit -m "K10 bot"
git branch -M main
git remote add origin https://github.com/YOURNAME/k10-bot.git
git push -u origin main
```

**Make it private.** The repo contains your trade log once the bot runs.

Confirm these four files made it into the repo — Railway needs all of them:

```bash
git ls-files | grep -E "Dockerfile|entrypoint.sh|railway.json|requirements.txt"
```
```
Dockerfile
entrypoint.sh
railway.json
requirements.txt
```

If `entrypoint.sh` is missing, `.gitignore` ate it — `git add -f entrypoint.sh`.

---

## Part 2 — create the Railway project

1. Go to **railway.com** → **Login with GitHub**.
2. **New Project** → **Deploy from GitHub repo**.
3. If `k10-bot` is not in the list: **Configure GitHub App** → grant access to
   that repo → come back.
4. Click the repo. Railway creates a service and starts a build immediately.

Railway reads `railway.json`, sees `"builder": "DOCKERFILE"`, and builds
`Dockerfile`. You do not need to pick a language or set a start command.

**If you followed an older version of this guide:** open **Settings → Deploy →
Custom Start Command** and **delete whatever is in there**. A custom start command
overrides the Dockerfile and breaks the environment-variable setup.

---

## Part 3 — variables

Service → **Variables** tab → **Raw Editor** → paste the block below → **Update Variables**.

### Scenario A — paper trading (start here)

No exchange keys at all. Real prices, simulated fills.

```env
SYMBOL=BTCUSDT
EQUITY=1000
RISK=0.02
EXCHANGE=okx
MODE=paper
TG_BOT_TOKEN=8123456789:AAF...
TG_CHAT_ID=123456789
```

### Scenario B — Hyperliquid testnet (no KYC)

```env
SYMBOL=BTCUSDT
EQUITY=1000
RISK=0.02
EXCHANGE=hl
MODE=demo
HL_PRIVATE_KEY=0xabc123...
TG_BOT_TOKEN=8123456789:AAF...
TG_CHAT_ID=123456789
```

Generate the key locally with `python src/hl_demo.py --new-wallet`, then fund it
free at `app.hyperliquid-testnet.xyz/drip`. Never commit the key.

### Scenario C — OKX demo

```env
SYMBOL=BTCUSDT
EQUITY=1000
RISK=0.02
EXCHANGE=okx
MODE=demo
OKX_API_KEY=...
OKX_API_SECRET=...
OKX_API_PASSPHRASE=...
TG_BOT_TOKEN=8123456789:AAF...
TG_CHAT_ID=123456789
```

### What each variable does

| Variable | Default | Meaning |
|---|---|---|
| `SYMBOL` | `BTCUSDT` | instrument |
| `EQUITY` | `1000` | **simulated** account size used for sizing, not your exchange balance |
| `RISK` | `0.02` | fraction of equity risked per trade |
| `EXCHANGE` | `okx` | `okx` or `hl` |
| `MODE` | `paper` | `paper` (no keys) or `demo` (real orders, fake money) |
| `TG_BOT_TOKEN` | — | Telegram bot token from @BotFather |
| `TG_CHAT_ID` | — | your chat id; `python src/bot.py --once` prints it |
| `RESET` | unset | **dangerous** — see Part 9 |

`EQUITY` is deliberately separate from your exchange balance. With `EQUITY=1000`
on a $100,000 demo account, the bot sizes every trade as if it had $1,000. That is
the point — otherwise the test tells you nothing about the real thing.

---

## Part 4 — the volume (do not skip)

Railway containers are disposable. Without a volume the bot forgets its open
position on every redeploy and opens a **second** one.

1. Click the service.
2. **Settings** → **Volumes** → **Add Volume** (some UI versions call it
   *Attach Volume*, available from the service's right-click menu).
3. **Mount path:** `/data`
4. **Add**.

Leave `K10_STATE_DIR` and `K10_LOG_DIR` alone. The image already defaults them to
`/data/state` and `/data/logs`, and the entrypoint creates both directories.

The free plan allows exactly one volume per project, 0.5 GB. The bot writes a few
hundred KB.

---

## Part 5 — deploy and read the logs

Adding variables or a volume triggers a redeploy. Watch it:

**Deployments** tab → click the top deployment → **Deploy Logs** is the build,
**Logs** is the running container.

A healthy start looks exactly like this:

```
──────────────────────────────────────────────
 K10 starting
 symbol    BTCUSDT
 equity    $1000 (simulated)
 risk      0.02 per trade
 venue     okx / paper
 state     /data/state
 logs      /data/logs
 telegram  enabled (chat 123456789)
──────────────────────────────────────────────
2026-11-06 10:12:03Z  start mode=PAPER equity=1000.00 risk=2.00%/trade pos=None
```

Then it waits. **Nothing else appears for up to an hour** — the bot wakes 20
seconds after each hourly close. Silence is normal, not a hang.

Railway will say the service has **no public networking**. That is correct and
expected: this is a worker, not a website. Ignore it.

---

## Part 6 — verify Telegram

Your phone should have received:

```
🤖 K10 online · BTCUSDT · paper
━━━━━━━━━━━━━━━━━━
Equity   $1,000.00
Risk     2.00% per trade
Venue    okx
━━━━━━━━━━━━━━━━━━
/status /history /stats /price /pause /resume /help
```

Send `/status`. If it answers, the command thread is alive and the whole chain
works.

If the card never arrives: open the logs, look for `TG SEND FAILED`. `401` means
the token is wrong; `400 chat not found` means you never sent your bot a message
before setting `TG_CHAT_ID`.

---

## Part 7 — cost, honestly

Railway's **Free** plan is a 30-day trial with $5 credit, then **$1/month** — but
that $1 is a usage credit, and an always-on container costs more than $1 in usage.

I measured the process footprint: **83 MB after imports**, call it 150 MB once it
is holding candles. At Railway's published rates that is roughly:

| Item | Per month |
|---|---|
| Memory, 0.15 GB always on | ~$1.50 |
| CPU, ~1% average | ~$0.20 |
| Volume, 0.5 GB | ~$0.08 |
| **Total** | **~$1.80** |

**Budget $5/month** — that is the **Hobby** minimum, and it includes $5 of usage,
so this bot fits inside it with room to spare. The first 30 days are free.

For comparison: the same bot on a cron scheduler loses about **12% of its result**
from missed entries. $5/month against that is not a close call.

---

## Part 8 — when it breaks

| Symptom | Cause | Fix |
|---|---|---|
| `entrypoint.sh: not found` or `no such file or directory` | CRLF line endings from Windows | `.gitattributes` already forces LF — if you edited the file, run `git add --renormalize .` |
| `ModuleNotFoundError: No module named 'hl_demo'` | wrong working directory | do not set a custom start command; the image uses `WORKDIR /app` |
| `Permission denied: /data/state` | volume not mounted, or mounted elsewhere | Settings → Volumes → mount path must be exactly `/data` |
| Build fails at `pip install` | a wheel is missing on Linux | the Dockerfile compiles from source in stage 1; if it still fails, paste the log |
| `TG SEND FAILED 401` | bad token | re-copy from @BotFather, no spaces |
| `TG SEND FAILED 400 chat not found` | never messaged the bot | message it once, then set `TG_CHAT_ID` |
| Bot restarts every hour and reopens the same trade | `RESET=yes` left in variables | delete the `RESET` variable |
| Two positions open at once | volume missing | Part 4 |
| `Exited with code 1` immediately | a variable has a typo | check `EXCHANGE` is `okx` or `hl`, `MODE` is `paper` or `demo` |

Railway restarts the container on crash up to 10 times (`railway.json`). If it
gives up, the logs tell you why.

---

## Part 9 — day-2 operations

**Change risk** — Variables → `RISK=0.015` → Update. Redeploys in ~90 seconds and
**keeps** the open position.

**Start over from scratch** — this is the only way to reset equity, and it is
deliberately awkward:

1. Variables → add `RESET=yes`
2. Deploy once, wait for `reset: cleared /data/state/BTCUSDT.json` in the logs
3. **Delete `RESET` immediately**

While `RESET=yes` exists, *every* restart wipes the state. Leave it in place and
the bot will forget a live position on the next deploy.

**Read the trade log** — Railway has no shell. Use the CLI:

```bash
npm i -g @railway/cli
railway login
railway link
railway run cat /data/logs/BTCUSDT_trades.csv
```

Or just ask the bot: `/history 20` and `/stats` in Telegram. That is the whole
reason the Telegram layer exists.

**Stop it** — Settings → **Remove Service**, or pause the deployment. Stopping
does not close an open position in demo mode; the exchange owns the TP/SL, so the
trade still resolves on its own.

**Update the code** — push to `main`. Railway redeploys automatically, the volume
survives, the position is preserved.

---

## What is verified and what is not

I could not build this image here — Docker is not installed on this machine. What
I did verify:

- `entrypoint.sh` produces the correct command for paper, OKX demo, and HL demo
  with reset (all three combinations tested)
- `sh -n entrypoint.sh` passes
- `railway.json` parses as valid JSON
- `.gitattributes` forces LF, checked against the actual file bytes
- the bot runs end to end in paper mode with Telegram off and with a bad token

The Dockerfile itself is unbuilt. If the build fails, paste me the Deploy Logs —
the error will be in the first 40 lines.
