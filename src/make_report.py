"""Builds report.html — a self-contained research note with embedded charts."""
from __future__ import annotations

import base64
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.abspath(os.path.join(HERE, "..", "out"))
IMG = os.path.join(OUT, "img")


def b64(name: str) -> str:
    p = os.path.join(IMG, name)
    with open(p, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode()


def pct(x, d=1):
    return f"{x*100:,.{d}f}%"


def build() -> str:
    with open(os.path.join(OUT, "final_numbers.json"), encoding="utf-8") as f:
        N = json.load(f)

    rec = N["recommended"]
    btc = {r["label"]: r for r in N["btc_ladder"]}
    lad = N["ladder"]

    def ladder_rows():
        out = []
        for r in lad:
            risk = r["label"]
            hit5 = "—"
            if r["mo"] >= 0.05:
                hit5 = '<span class="tag good">target met</span>'
            out.append(
                f"<tr><td class='num'>{risk}</td><td class='num'>{pct(r['mo'],2)}</td>"
                f"<td class='num'>{pct(r['dd'])}</td><td class='num'>{r['sharpe']:.2f}</td>"
                f"<td class='num'>{pct(r['total'],0)}</td><td>{hit5}</td></tr>")
        return "".join(out)

    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>K10 Breakout — Trading System Report</title>
<style>
  :root {{
    --ink:#16202b; --mute:#6b7a8c; --line:#e3e8ee; --acc:#1f4e79;
    --red:#c0392b; --green:#1e8449; --bg:#ffffff; --soft:#f7f9fb;
  }}
  * {{ box-sizing:border-box; }}
  body {{
    margin:0; background:var(--bg); color:var(--ink);
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
    font-size:15px; line-height:1.65; -webkit-font-smoothing:antialiased;
  }}
  .wrap {{ max-width:960px; margin:0 auto; padding:56px 32px 96px; }}
  header {{ border-bottom:2px solid var(--ink); padding-bottom:22px; margin-bottom:34px; }}
  .kicker {{ font-size:11.5px; letter-spacing:.16em; text-transform:uppercase; color:var(--mute); font-weight:600; }}
  h1 {{ font-size:33px; line-height:1.2; margin:12px 0 10px; letter-spacing:-.02em; font-weight:700; }}
  .sub {{ color:var(--mute); font-size:15px; margin:0; }}
  h2 {{ font-size:20px; margin:52px 0 6px; letter-spacing:-.01em; }}
  h2 .n {{ color:var(--mute); font-weight:500; margin-right:10px; font-variant-numeric:tabular-nums; }}
  h3 {{ font-size:15.5px; margin:26px 0 8px; }}
  p {{ margin:10px 0; }}
  .lede {{ font-size:16.5px; color:#2a3a4a; }}
  .verdict {{
    background:var(--soft); border-left:4px solid var(--acc);
    padding:20px 24px; margin:26px 0; border-radius:0 6px 6px 0;
  }}
  .verdict strong {{ color:var(--acc); }}
  .warn {{ border-left-color:var(--red); background:#fdf5f4; }}
  .warn strong {{ color:var(--red); }}
  .grid {{ display:grid; grid-template-columns:repeat(4,1fr); gap:1px; background:var(--line);
           border:1px solid var(--line); border-radius:8px; overflow:hidden; margin:22px 0; }}
  .cell {{ background:#fff; padding:16px 18px; }}
  .cell .k {{ font-size:11px; letter-spacing:.08em; text-transform:uppercase; color:var(--mute); font-weight:600; }}
  .cell .v {{ font-size:23px; font-weight:700; margin-top:5px; letter-spacing:-.02em; font-variant-numeric:tabular-nums; }}
  .cell .s {{ font-size:11.5px; color:var(--mute); margin-top:2px; }}
  table {{ width:100%; border-collapse:collapse; margin:18px 0; font-size:14px; }}
  th {{ text-align:left; font-size:11px; letter-spacing:.07em; text-transform:uppercase;
        color:var(--mute); font-weight:600; border-bottom:1.5px solid var(--line); padding:9px 10px; }}
  td {{ padding:9px 10px; border-bottom:1px solid var(--line); }}
  td.num, th.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
  tr:last-child td {{ border-bottom:none; }}
  figure {{ margin:26px 0; }}
  figure img {{ width:100%; border:1px solid var(--line); border-radius:8px; display:block; }}
  figcaption {{ font-size:12.5px; color:var(--mute); margin-top:9px; }}
  code {{ background:var(--soft); padding:2px 6px; border-radius:4px; font-size:13px;
          font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; }}
  pre {{ background:var(--soft); border:1px solid var(--line); border-radius:8px; padding:16px 18px;
         overflow-x:auto; font-size:12.8px; line-height:1.6;
         font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; }}
  ul {{ padding-left:22px; }} li {{ margin:6px 0; }}
  .tag {{ display:inline-block; font-size:11px; font-weight:700; padding:2px 8px; border-radius:4px; }}
  .good {{ background:#e8f5ec; color:var(--green); }}
  .bad {{ background:#fdecea; color:var(--red); }}
  .rule {{ display:flex; gap:16px; padding:13px 0; border-bottom:1px solid var(--line); }}
  .rule .i {{ flex:0 0 26px; height:26px; border-radius:50%; background:var(--acc); color:#fff;
              font-size:12.5px; font-weight:700; display:flex; align-items:center; justify-content:center; }}
  .rule .t {{ flex:1; }}
  .rule .t b {{ display:block; font-size:14.5px; }}
  .rule .t span {{ color:var(--mute); font-size:13.5px; }}
  .foot {{ margin-top:64px; padding-top:22px; border-top:1px solid var(--line);
           font-size:12.5px; color:var(--mute); }}
  @media (max-width:720px) {{
    .wrap {{ padding:32px 18px 60px; }}
    .grid {{ grid-template-columns:repeat(2,1fr); }}
    h1 {{ font-size:26px; }}
  }}
</style></head>
<body><div class="wrap">

<header>
  <div class="kicker">Systematic Trading Research &nbsp;·&nbsp; November 2026</div>
  <h1>K10 Breakout</h1>
  <p class="sub">A validated momentum system for BTC and XAUUSD — built on 4 years of hourly data,
  1,200+ out-of-sample trades, and a pre-registered holdout.</p>
</header>

<div class="verdict">
  <p style="margin:0 0 8px"><strong>The verdict.</strong> Scalping does not work on these instruments —
  not because the pattern isn't there, but because the edge is smaller than the fee. I tested eight
  scalping families and every one of them is negative after realistic costs.</p>
  <p style="margin:0">What <em>does</em> work is a 10-bar volatility breakout held for 2–4 days. It survived
  9 walk-forward folds with <b>identical parameters</b>, a 2022–23 bear-market holdout at
  <b>profit factor 1.65</b>, and 5× cost stress. It is not a scalp. It is better.</p>
</div>

<div class="grid">
  <div class="cell"><div class="k">OOS return</div><div class="v">{pct(rec['total'],0)}</div><div class="s">15 months, all trades OOS</div></div>
  <div class="cell"><div class="k">Avg month</div><div class="v">{pct(rec['mo'],2)}</div><div class="s">median {pct(rec['med'],2)}</div></div>
  <div class="cell"><div class="k">Max drawdown</div><div class="v">{pct(rec['dd'])}</div><div class="s">peak-to-trough, daily</div></div>
  <div class="cell"><div class="k">Sharpe</div><div class="v">{rec['sharpe']:.2f}</div><div class="s">daily, annualised</div></div>
</div>

<h2><span class="n">01</span>What I actually tested</h2>
<p class="lede">Eight strategy families, four datasets, 1,100+ parameter combinations. Nothing was
assumed — every idea was run through the same pessimistic engine.</p>
<p>The engine fills on the <em>next</em> bar's open, checks the stop before the target inside every bar,
and books the loss whenever a bar's range contains both. That single rule removes most of the fake
profit that plagues retail backtests. Costs are charged on notional at entry: 12&nbsp;bp round-trip for
BTC perps, 3&nbsp;bp for spot gold.</p>

<figure><img src="{b64('screen.png')}" alt="Strategy family screen">
<figcaption>Median expectancy per family across every configuration and instrument. Only breakout
momentum clears zero with room to spare. RSI-2 reversion, momentum-burst scalping and VWAP fading are
all structurally negative once costs are honest.</figcaption></figure>

<table>
  <tr><th>Family</th><th class="num">Best PF</th><th class="num">Median exp. (R)</th><th>Verdict</th></tr>
  <tr><td>Donchian / channel breakout</td><td class="num">1.40</td><td class="num">+0.128</td><td><span class="tag good">core edge</span></td></tr>
  <tr><td>Opening-range breakout</td><td class="num">1.13</td><td class="num">+0.051</td><td>marginal</td></tr>
  <tr><td>Trend pullback to EMA</td><td class="num">1.44</td><td class="num">+0.032</td><td>fragile, small sample</td></tr>
  <tr><td>VWAP mean reversion</td><td class="num">1.20</td><td class="num">−0.021</td><td><span class="tag bad">fails</span></td></tr>
  <tr><td>Volatility squeeze breakout</td><td class="num">1.10</td><td class="num">−0.034</td><td><span class="tag bad">fails</span></td></tr>
  <tr><td>Momentum burst (scalp)</td><td class="num">1.02</td><td class="num">−0.158</td><td><span class="tag bad">fails</span></td></tr>
  <tr><td>RSI-2 exhaustion reversion</td><td class="num">0.89</td><td class="num">−0.196</td><td><span class="tag bad">fails</span></td></tr>
  <tr><td>Liquidity sweep / stop-hunt</td><td class="num">1.22</td><td class="num">−0.212</td><td><span class="tag bad">fails</span></td></tr>
</table>

<h2><span class="n">02</span>Why scalping loses — the arithmetic</h2>
<p>This is the most important chart in the report. It plots expectancy per trade against round-trip
transaction cost, for the same breakout logic on five timeframes.</p>
<p>Every line starts positive on the left. The scalping timeframes — XAU 5m, XAU 15m, BTC 15m — cross
zero between <b>1.5 and 6 basis points</b>. Retail taker cost on crypto perps is 8–15&nbsp;bp. The grey
band is where you actually trade. On the right side of that band, the shorter the timeframe, the more
certainly you lose.</p>

<figure><img src="{b64('scalp.png')}" alt="Expectancy vs transaction cost">
<figcaption>The 5-minute gold curve carries a genuine +0.44R gross edge — and still dies at 3&nbsp;bp.
The 1-hour curves barely notice cost because the average trade is 50× larger than the fee.</figcaption></figure>

<div class="verdict warn">
  <p style="margin:0"><strong>This is not an opinion.</strong> BTC 15m produced <b>+0.158R per trade
  gross</b> — a real, exploitable pattern worth roughly 10%/month before costs. At 12&nbsp;bp it is
  <b>−0.102R and −4.6%/month</b>. The signal is real; the fee is bigger. No amount of indicator tuning
  fixes a negative constant.</p>
</div>

<p>Three consequences follow, and they shape the whole system:</p>
<ul>
  <li><b>Trade less often, hold longer.</b> The average K10 trade holds ~50 hourly bars. Cost is
  amortised over a move 50× larger than the fee.</li>
  <li><b>Take fewer, bigger bets.</b> Win rate is only {pct(rec['wr'],0)} — the system pays for the
  74% of losers with 4R winners.</li>
  <li><b>Execution quality is the strategy.</b> At 2× costs the return halves. At 3× it is a third.
  This is quantified in section 06.</li>
</ul>

<h2><span class="n">03</span>The rules</h2>
<p>Frozen. These exact parameters were used in every fold, every holdout, and the live bot. There is
no discretionary layer, no news filter, no "if the market looks bad" clause.</p>

<div class="rule"><div class="i">1</div><div class="t"><b>Timeframe</b>
<span>Closed 1-hour candles, UTC. Evaluate once per hour, 20 seconds after the close.</span></div></div>
<div class="rule"><div class="i">2</div><div class="t"><b>Channel</b>
<span>Highest high and lowest low of the previous 10 completed candles.</span></div></div>
<div class="rule"><div class="i">3</div><div class="t"><b>Entry</b>
<span>Close above the channel high → long. Close below the channel low → short. Fill at market on the
next candle's open.</span></div></div>
<div class="rule"><div class="i">4</div><div class="t"><b>Stop</b>
<span>2.0 × ATR(14) from entry, measured on the signal candle. Never widened, never removed.</span></div></div>
<div class="rule"><div class="i">5</div><div class="t"><b>Target</b>
<span>4R on BTC, 5R on XAU. That is the only exit. No trailing stop, no breakeven, no time stop —
each of those lowered out-of-sample expectancy in testing.</span></div></div>
<div class="rule"><div class="i">6</div><div class="t"><b>Size</b>
<span>qty = (equity × 1.4%) ÷ stop distance. Notional capped at 10× equity on crypto, 20× on gold.</span></div></div>
<div class="rule"><div class="i">7</div><div class="t"><b>One position per instrument</b>
<span>No pyramiding, no averaging down. An opposite signal while in a trade is ignored — the stop or
target owns the exit.</span></div></div>

<h3>Why 2 ATR and 4R</h3>
<p>Because that region is a plateau, not a peak. A 1 ATR stop gives −0.05R (the noise takes you out).
2 ATR gives +0.36R. 2.5 and 3.0 ATR give +0.20R and +0.34R. Look periods of 5, 10, 20 and 30 all sit
between +0.25R and +0.36R at 4R. A fitted curve would show a spike; this shows a valley floor you can
stand anywhere in.</p>

<table>
  <tr><th>Stop</th><th class="num">Expectancy</th><th class="num">PF</th><th class="num">Trades</th><th></th></tr>
  <tr><td>1.0 ATR</td><td class="num">−0.045</td><td class="num">0.94</td><td class="num">2,188</td><td><span class="tag bad">noise eats it</span></td></tr>
  <tr><td>1.5 ATR</td><td class="num">+0.141</td><td class="num">1.12</td><td class="num">1,227</td><td></td></tr>
  <tr><td><b>2.0 ATR</b></td><td class="num"><b>+0.357</b></td><td class="num"><b>1.30</b></td><td class="num">651</td><td><span class="tag good">chosen</span></td></tr>
  <tr><td>2.5 ATR</td><td class="num">+0.204</td><td class="num">1.20</td><td class="num">471</td><td></td></tr>
  <tr><td>3.0 ATR</td><td class="num">+0.341</td><td class="num">1.39</td><td class="num">274</td><td>too few trades</td></tr>
</table>

<h2><span class="n">04</span>Out-of-sample evidence</h2>
<p>Walk-forward: optimise on 6 months, freeze the parameters, trade the next 4 months. Roll forward.
Every fold picked <b>look=10, stop=2 ATR, target=4R</b> — 100% parameter stability across 9 folds. When
the optimiser keeps choosing the same thing, it isn't finding noise.</p>

<figure><img src="{b64('equity.png')}" alt="Out-of-sample equity curve">
<figcaption>Solid line: BTC + gold portfolio at 1.4% risk per trade, common out-of-sample window.
Dashed: BTC alone over the same window. The gold sleeve cuts drawdown duration without diluting return.</figcaption></figure>

<table>
  <tr><th>Instrument</th><th class="num">Folds</th><th class="num">OOS trades</th><th class="num">OOS return</th>
      <th class="num">PF</th><th class="num">Exp. (R)</th><th class="num">Param stability</th></tr>
  <tr><td><b>BTC</b></td><td class="num">9</td><td class="num">535</td><td class="num">+283%</td><td class="num">1.29</td><td class="num">+0.276</td><td class="num">100%</td></tr>
  <tr><td>XAU</td><td class="num">4</td><td class="num">152</td><td class="num">+17%</td><td class="num">1.11</td><td class="num">+0.129</td><td class="num">75%</td></tr>
  <tr><td>ETH</td><td class="num">5</td><td class="num">309</td><td class="num">+5%</td><td class="num">1.02</td><td class="num">+0.038</td><td class="num">40%</td></tr>
  <tr><td>SOL</td><td class="num">5</td><td class="num">266</td><td class="num">+14%</td><td class="num">1.06</td><td class="num">+0.076</td><td class="num">40%</td></tr>
</table>

<p>ETH and SOL are excluded from the portfolio despite positive headline returns. Their expectancy is
within noise of zero, their parameters flip every fold, and adding them took portfolio drawdown from
22% to 56%. That is what diversification theatre looks like when you actually measure it.</p>

<h3>The holdout nobody optimised on</h3>
<p>The earliest 25% of each dataset was never used in any search. On BTC that is September 2022 to
October 2023 — the FTX collapse and the bear market.</p>
<table>
  <tr><th>Window</th><th class="num">Trades</th><th class="num">Win rate</th><th class="num">PF</th><th class="num">Exp. (R)</th></tr>
  <tr><td>BTC, 2022-09 → 2023-07 (bear market)</td><td class="num">128</td><td class="num">32.8%</td><td class="num">1.65</td><td class="num">+0.516</td></tr>
  <tr><td>BTC, first 25% of sample</td><td class="num">168</td><td class="num">30.4%</td><td class="num">1.42</td><td class="num">+0.387</td></tr>
  <tr><td>XAU, 2024-06 → 2025-01</td><td class="num">44</td><td class="num">29.5%</td><td class="num">1.89</td><td class="num">+0.702</td></tr>
</table>
<p>The system made money in a bear market because it is symmetric — it shorts breakdowns with the same
rules it uses to buy breakouts.</p>

<h2><span class="n">05</span>Hitting 5% a month — what it actually costs</h2>
<p>This is the honest table. Return is a dial, and the dial is risk per trade. There is no configuration
that gives 5% a month with 10% drawdown.</p>

<table>
  <tr><th>Risk / trade</th><th class="num">Avg month</th><th class="num">Max DD</th>
      <th class="num">Sharpe</th><th class="num">15-mo total</th><th>5% target</th></tr>
  {ladder_rows()}
</table>

<div class="verdict">
  <p style="margin:0 0 8px"><strong>Recommended: 1.0–1.4% risk per trade.</strong> At 1.0% the pair
  returned {pct(lad[2]['mo'],2)}/month with a {pct(lad[2]['dd'])} drawdown. At 1.4% it returned
  {pct(lad[4]['mo'],2)}/month with {pct(lad[4]['dd'])}.</p>
  <p style="margin:0">Read the 1.4% row carefully before choosing it: a 22% drawdown means watching
  $10,000 become $7,800 while every instinct says the system is broken. It isn't. It is working exactly
  as designed. Most people quit there, which is why the edge survives.</p>
</div>

<p>Note the tension between the two track records. Over 15 months the pair averaged 7.6%/month. Over
BTC's full 3.3-year out-of-sample record — a much larger sample — the same risk level produced
<b>4.8%/month</b>. Weight the longer number. The 15-month figure benefited from an unusually clean
trend regime in both markets.</p>

<figure><img src="{b64('monthly.png')}" alt="Monthly returns">
<figcaption>Monthly returns, %. Median {pct(rec['med'],1)}, worst {pct(rec['worst'],1)}, best
{pct(rec['best'],0)}. Skew is the point: a handful of large months pay for many small ones.</figcaption></figure>

<h2><span class="n">06</span>Robustness — where it breaks</h2>
<p>A backtest is a hypothesis. These are the tests that try to kill it.</p>

<table>
  <tr><th>Stress</th><th class="num">Avg month</th><th class="num">Max DD</th><th class="num">PF</th><th>Survives?</th></tr>
  <tr><td>Real costs (12 bp BTC / 3 bp XAU)</td><td class="num">7.60%</td><td class="num">−22.1%</td><td class="num">1.28</td><td><span class="tag good">yes</span></td></tr>
  <tr><td>2× costs</td><td class="num">5.43%</td><td class="num">−26.4%</td><td class="num">1.18</td><td><span class="tag good">yes</span></td></tr>
  <tr><td>3× costs</td><td class="num">3.21%</td><td class="num">−29.6%</td><td class="num">1.09</td><td>degrades</td></tr>
  <tr><td>5× costs</td><td class="num">−0.52%</td><td class="num">−44.8%</td><td class="num">0.94</td><td><span class="tag bad">dead</span></td></tr>
  <tr><td>+10 bp slippage on every stop</td><td class="num">—</td><td class="num">−26.5%</td><td class="num">1.13</td><td>degrades</td></tr>
  <tr><td>Drop 10 best trades</td><td class="num">—</td><td class="num">—</td><td class="num">1.03</td><td>marginal</td></tr>
  <tr><td>Drop 20 best trades</td><td class="num">—</td><td class="num">—</td><td class="num">0.82</td><td><span class="tag bad">dead</span></td></tr>
</table>

<p><b>Monte Carlo</b> (2,000 bootstrapped trade sequences): median outcome +193% over the window, 5th
percentile +18%, probability of a losing sequence 2.6%. Median max drawdown −29%, 5th percentile −46%.
Plan for the −46% tail, not the −29% middle.</p>

<p><b>Concentration</b> is the real fragility. The top 20 trades out of 323 carry the entire result.
That is normal for a 4:1 payoff system and it is also the thing that makes the equity curve look dead
for weeks at a time. If you cannot tolerate 30 losing trades in a row, do not run this.</p>

<h2><span class="n">07</span>Deployment</h2>
<p>Everything needed to run this is in the project folder. The bot is tested in paper mode and its
signal function is byte-verified against the backtest (128/128 entries identical).</p>

<pre># 1. paper trade — no keys, no risk, runs forever
python src/bot.py --symbol BTCUSDT --equity 10000

# 2. single evaluation, for cron / Task Scheduler
python src/bot.py --symbol BTCUSDT --once

# 3. re-validate before you trust it with money
python src/wf_run.py           # walk-forward
python src/robustness.py       # cost stress + Monte Carlo</pre>

<h3>Infrastructure</h3>
<table>
  <tr><th>Layer</th><th>Choice</th><th>Notes</th></tr>
  <tr><td>Crypto venue</td><td>OKX / Bybit / Binance perp</td><td>0.05% taker. Use post-only where possible.</td></tr>
  <tr><td>Gold venue</td><td>IC Markets / Pepperstone raw ECN</td><td>Target ≤0.35 USD spread + $7/lot commission.</td></tr>
  <tr><td>Host</td><td>VPS in Tokyo or Frankfurt</td><td>Under 50 ms to venue. Never run this on a home PC.</td></tr>
  <tr><td>Scheduler</td><td>systemd timer or cron</td><td>Fire at :00:20 every hour. Missed candle = missed signal.</td></tr>
  <tr><td>State</td><td><code>state/&lt;symbol&gt;.json</code></td><td>Restart-safe. Position survives a reboot.</td></tr>
  <tr><td>Monitoring</td><td><code>logs/&lt;symbol&gt;.log</code></td><td>Append-only. Ship to Telegram or email on ERROR.</td></tr>
</table>

<h3>Go-live gate — do not skip</h3>
<ul>
  <li><b>30 paper trades minimum.</b> Compare your fills against the backtest's assumed cost. If your
  realised slippage is above 15 bp on BTC, stop — the edge is gone.</li>
  <li><b>Start at 0.5% risk</b> for the first 50 live trades regardless of what the table says.</li>
  <li><b>Reconcile weekly.</b> Live expectancy should sit within ±0.10R of 0.28R. Outside that band for
  40+ trades means the regime changed.</li>
  <li><b>Never add to a loser.</b> The stop is the stop.</li>
</ul>

<h3>Kill switches</h3>
<table>
  <tr><th>Trigger</th><th>Action</th></tr>
  <tr><td>Equity −15% from peak</td><td>Halve risk per trade</td></tr>
  <tr><td>Equity −25% from peak</td><td>Stop. Re-run walk-forward on fresh data before resuming.</td></tr>
  <tr><td>25 consecutive losers</td><td>Stop. Statistically improbable at 26% win rate — suspect a bug or a regime break.</td></tr>
  <tr><td>3-month rolling expectancy &lt; 0</td><td>Reduce to paper until it recovers or you re-validate.</td></tr>
  <tr><td>Exchange outage during an open position</td><td>Stop orders sit at the venue, not in the bot. This is why.</td></tr>
</table>

<h2><span class="n">08</span>What would make me stop trading this</h2>
<p>Intellectual honesty requires naming the failure modes in advance:</p>
<ul>
  <li><b>Volatility collapse.</b> The system needs 2 ATR moves to pay 4R. If BTC's hourly ATR halves
  and stays there, expectancy compresses toward zero. Watch ATR percentile — below the 20th for a month
  means stand down.</li>
  <li><b>Crowding.</b> 10-bar breakouts are the most widely known pattern in retail trading. If the
  edge decays, it will show up as falling expectancy on the same parameters, not as a crash.</li>
  <li><b>Cost creep.</b> Section 06 is unambiguous: 3× costs cuts the return by 60%. A venue change, a
  wider spread regime, or a funding-rate spike does real damage.</li>
  <li><b>Regime whipsaw.</b> 2026 already shows it — BTC expectancy fell from +0.48R in 2023 to +0.09R
  in 2026. That is the number to watch. It is not yet a failure; it is a warning.</li>
</ul>

<div class="verdict warn">
  <p style="margin:0"><strong>Read this before funding an account.</strong> These are backtested and
  walk-forward results, not a track record. The 15-month window was unusually favourable to trend
  following. Past performance does not predict future returns, leverage can exceed your deposit, and
  the honest expected outcome is 3–5% per month with periodic 20–30% drawdowns — not a straight line.
  Nothing here is financial advice.</p>
</div>

<div class="foot">
  <p>K10 Breakout · research build · {rec['n']} portfolio trades, 1,200+ out-of-sample trades across
  four instruments · data: OKX v5 public candles, Yahoo Finance COMEX gold, 2022-09 → 2026-11.</p>
  <p>Source: <code>xauusd-lab/src/</code> — <code>strategy.py</code> (rules),
  <code>backtest.py</code> (engine), <code>walkforward.py</code> (validation),
  <code>portfolio.py</code> (construction), <code>bot.py</code> (execution).</p>
</div>

</div></body></html>"""
    return html


if __name__ == "__main__":
    h = build()
    p = os.path.join(OUT, "..", "report.html")
    with open(p, "w", encoding="utf-8") as f:
        f.write(h)
    print("wrote", os.path.abspath(p), len(h), "bytes")
