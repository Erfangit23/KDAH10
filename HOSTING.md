# Where to run the bot (no VPS)

Plain English. Read the table, pick one, follow that section.

---

## The key fact that makes this easy

The bot **does not need to be online all the time**.

Because the demo/live adapter sends **TP and SL as algo orders attached to the entry**,
the exchange owns the exit. Your position closes correctly even if your bot is dead,
your laptop is off, or the host is rebooting.

The bot only needs to wake up **once per hour for about 40 seconds** to check for a new
breakout. That is a cron job, not a server.

---

## Options

| Host | Cost | Always-on? | Fit for this bot |
|---|---|---|---|
| **GitHub Actions** | **free** (2,000 min/mo private repo) | cron, hourly | **Best.** 730 min/mo needed |
| **Oracle Cloud Always Free** | free forever | yes, real VM | Best if you want zero delay |
| **Railway** | ~$1.80 usage, $5 Hobby min | yes | **Simplest.** See `RAILWAY_SETUP.md` |
| Render free | free | **sleeps after 15 min** | Bad fit |
| Fly.io | no free tier anymore | — | No |
| PythonAnywhere free | free | yes | **Blocked** — outbound whitelist, OKX unreachable |
| Cloudflare Workers | free | cron | Needs a full rewrite, no pandas |

### Cost of being late

GitHub's cron can fire 5–15 minutes after the hour. I measured what that costs on real
BTC 15-minute data:

| Delay | Typical price move | In R (1.33% stop) |
|---|---|---|
| 5 min | 0.053% | 0.04R |
| **10 min** | **0.074%** | **0.06R** |
| 30 min | 0.129% | 0.10R |

0.06R against a +0.30R expectancy. Acceptable for a demo test. If you go live with real
money later, use the Oracle VM and get it under 2 minutes.

---

## Option A — GitHub Actions (free, recommended)

### 1. Create a private repo

Private, not public. The repo will contain your trade log.

### 2. Push the project

```bash
cd "C:/Users/Asus/WorkBuddy AI/2026-11-05-21-51-49/xauusd-lab"
git init
git add .
git commit -m "K10 bot"
git branch -M main
git remote add origin https://github.com/YOURNAME/k10-bot.git
git push -u origin main
```

`data/*.csv` is gitignored — the bot downloads candles live, so the repo stays small.

### 3. Add your OKX demo keys

Repo → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**

Add all three, exact names:
```
OKX_API_KEY
OKX_API_SECRET
OKX_API_PASSPHRASE
```

### 4. Allow the bot to save its state

Repo → **Settings** → **Actions** → **General** → **Workflow permissions**
→ select **Read and write permissions** → Save.

**Do not skip this.** Without it the state commit fails and the bot forgets its open
position every hour. This is the #1 thing people get wrong.

### 5. Test it now

Repo → **Actions** tab → **k10-hourly** → **Run workflow**.

Open the run and check the last step, `show log tail`. You want to see either
`start mode=DEMO-EXCHANGE ...` or a clean `CLOSE`/`OPEN` line — not a traceback.

### 6. It now runs every hour at :06

Change the schedule in `.github/workflows/k10-hourly.yml` if you want a different minute.

### Two GitHub quirks you should know

1. **Scheduled workflows are disabled after 60 days of repo inactivity.** The state
   commit at the end of every run prevents this — as long as trades keep happening,
   the repo stays active. If it ever goes quiet, GitHub emails you.
2. **Cron is UTC.** `6 * * * *` = 6 minutes past every hour, UTC. Since the strategy
   runs every hour, timezone does not matter.

---

## Option B — Oracle Cloud Always Free (real VPS, free forever)

Use this when you want the bot to fire within 60 seconds of the candle close.

1. Sign up at **cloud.oracle.com** — a card is required for identity check, not charged.
2. Create an **Always Free** instance: shape `VM.Standard.A1.Flex` (ARM, up to 4 cores
   / 24 GB) or `VM.Standard.E2.1.Micro` (x86). Ubuntu 22.04.
3. Open the firewall for outbound only — you need nothing inbound. Do **not** open
   ports you do not need.
4. Install and run:

```bash
sudo apt update && sudo apt install -y python3-pip git
git clone https://github.com/YOURNAME/k10-bot.git && cd k10-bot
pip3 install -r requirements.txt

export OKX_API_KEY="..."
export OKX_API_SECRET="..."
export OKX_API_PASSPHRASE="..."

# long-running mode - no --once flag
python3 src/bot.py --symbol BTCUSDT --equity 1000 --risk 0.02 --demo
```

5. Keep it alive with systemd (survives reboot):

```ini
# /etc/systemd/system/k10.service
[Unit]
Description=K10 bot
After=network-online.target

[Service]
WorkingDirectory=/home/ubuntu/k10-bot
Environment=OKX_API_KEY=...
Environment=OKX_API_SECRET=...
Environment=OKX_API_PASSPHRASE=...
ExecStart=/usr/bin/python3 src/bot.py --symbol BTCUSDT --equity 1000 --risk 0.02 --demo
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now k10
journalctl -u k10 -f
```

The free ARM instances are sometimes unavailable in popular regions. Try a different
region if you get "out of capacity".

---

## Option C — Railway (~$1.80/month of usage, $5 Hobby minimum)

The exact walkthrough is in **`RAILWAY_SETUP.md`** — follow that one, it is current.
Summary:

1. Push to GitHub (same as Option A, steps 1–2).
2. railway.com → **New Project** → **Deploy from GitHub repo**. It finds the
   `Dockerfile` and builds it; no start command needed.
3. **Variables** → set `EXCHANGE`, `MODE`, `RISK`, plus the venue keys and the two
   Telegram variables. `entrypoint.sh` turns them into the command line.
4. **Settings → Volumes** → mount at **`/data`** — otherwise the container restarts
   and forgets the position.

Pricing, measured rather than assumed: the container idles at **83 MB**, so usage
works out to roughly **$1.80/month**. The **Free** plan is a 30-day trial with $5
credit, then $1/month of credit — which probably will not cover an always-on
container. Budget the **Hobby** plan at $5/month, which includes $5 of usage.
Cron jobs are trial-only on the free plan, so run the long-lived process.

---

## What I would actually do

1. **Now, for the demo test:** Railway, because a missed entry costs about 12% of
   the result and a cron scheduler will miss some. `RAILWAY_SETUP.md` has the steps.
2. **If the demo works and you go live:** move to the Oracle free VM and get the delay
   under 2 minutes. The cost of latency scales with how much money is on the line.
3. **Never** run it from your laptop as the only copy. Sleep, reboot, and a closed lid
   will all silently skip entries.

---

## One safety rule

The workflow commits `state/` and `logs/` back to the repo every hour. That is your
audit trail. Do not delete those commits — after 30 demo trades they are the only
evidence of whether the strategy works in reality.
