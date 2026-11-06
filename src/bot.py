"""
K10 Breakout — live/paper execution bot for OKX perpetuals.

    python bot.py --symbol BTCUSDT --equity 10000 --paper
    python bot.py --symbol BTCUSDT --once          # single evaluation (cron)

Paper mode needs NO api keys — it reads public candles and simulates fills.
Live mode is deliberately left as an adapter you must implement and test
yourself (see LiveBroker below); it refuses to run until you do.

State is persisted to state/<symbol>.json so a restart never loses a position.
Every decision is appended to logs/<symbol>.log and logs/<symbol>_trades.csv.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import time
from datetime import datetime, timezone

import pandas as pd
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tg
from strategy import SPECS, signal, position_size, risk_reward_check

HERE = os.path.dirname(os.path.abspath(__file__))
# overridable so a container can point both at one mounted volume
STATE_DIR = os.environ.get("K10_STATE_DIR") or os.path.join(HERE, "..", "state")
LOG_DIR = os.environ.get("K10_LOG_DIR") or os.path.join(HERE, "..", "logs")
os.makedirs(STATE_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

OKX = "https://www.okx.com"
UA = {"User-Agent": "k10-bot/1.0"}
BAR_MS = 3_600_000

# Telegram: a disabled notifier prints to the console instead of sending.
NOTIFY = tg.Notifier.disabled()
# Shared with the command thread so /status can answer without a live loop.
CTX: dict = {"symbol": "BTCUSDT", "mode": "paper", "spec": None,
             "broker": None, "feed": None, "leverage_set": 10}


# --------------------------------------------------------------------------- #
class OKXFeed:
    """Public market data. No credentials required."""

    def __init__(self, inst: str = "BTC-USDT-SWAP"):
        self.inst = inst

    def candles(self, limit: int = 300) -> pd.DataFrame:
        for attempt in range(5):
            try:
                r = requests.get(f"{OKX}/api/v5/market/candles",
                                 params={"instId": self.inst, "bar": "1H", "limit": str(limit)},
                                 headers=UA, timeout=15)
                js = r.json()
                if js.get("code") == "0":
                    break
            except Exception:
                time.sleep(1 + attempt)
        else:
            raise RuntimeError("OKX feed unavailable")

        rows = []
        now = time.time() * 1000
        for c in js["data"]:
            ts = int(c[0])
            if ts + BAR_MS > now:          # still forming -> drop
                continue
            rows.append([ts, float(c[1]), float(c[2]), float(c[3]), float(c[4]), float(c[5])])
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
        df["ts"] = pd.to_datetime(df.ts, unit="ms", utc=True)
        return df.sort_values("ts").reset_index(drop=True)

    def last_price(self) -> float:
        r = requests.get(f"{OKX}/api/v5/market/ticker",
                         params={"instId": self.inst}, headers=UA, timeout=10)
        return float(r.json()["data"][0]["last"])


# --------------------------------------------------------------------------- #
class PaperBroker:
    """Fills at the observed price, charges round-trip cost on exit."""

    def __init__(self, spec, equity: float, state_path: str):
        self.spec = spec
        self.path = state_path
        self.s = self._load(equity)

    def _load(self, equity: float) -> dict:
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                s = json.load(f)
            if abs(float(s.get("equity", equity)) - equity) > 0.01:
                print(f"note: resuming saved equity ${s['equity']:.2f} "
                      f"(ignored --equity {equity:.2f}); use --reset to start over")
            return s
        return {"equity": equity, "start_equity": equity, "position": None,
                "last_candle": None, "n_trades": 0, "wins": 0, "realized": 0.0}

    def save(self) -> None:
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.s, f, indent=2, default=str)

    # -- position lifecycle -------------------------------------------------
    def open(self, side: str, price: float, stop: float, target: float, ts) -> dict:
        qty = position_size(self.s["equity"], price, stop, self.spec)
        pos = dict(side=side, entry=price, stop=stop, target=target, qty=qty,
                   opened_at=str(ts), risk_cash=self.s["equity"] * self.spec.risk_pct)
        self.s["position"] = pos
        self.save()
        return pos

    def check_exit(self, high: float, low: float, price: float) -> tuple[str, float] | None:
        p = self.s["position"]
        if not p:
            return None
        if p["side"] == "long":
            if low <= p["stop"]:
                return "stop", min(p["stop"], price)
            if high >= p["target"]:
                return "target", p["target"]
        else:
            if high >= p["stop"]:
                return "stop", max(p["stop"], price)
            if low <= p["target"]:
                return "target", p["target"]
        return None

    def close(self, reason: str, price: float) -> dict:
        p = self.s["position"]
        side = 1 if p["side"] == "long" else -1
        gross = (price - p["entry"]) * side * p["qty"]
        cost = self.spec.cost_bps / 1e4 * p["qty"] * p["entry"]
        pnl = gross - cost
        self.s["equity"] += pnl
        self.s["realized"] += pnl
        self.s["n_trades"] += 1
        self.s["wins"] += int(pnl > 0)
        rec = dict(t_in=p["opened_at"], t_out=datetime.now(timezone.utc).isoformat(),
                   side=p["side"], entry=p["entry"], exit=price, stop=p["stop"],
                   target=p["target"], qty=p["qty"], pnl=pnl,
                   r=pnl / p["risk_cash"] if p["risk_cash"] else 0.0,
                   reason=reason, equity_after=self.s["equity"])
        self.s["position"] = None
        self.save()
        return rec


# --------------------------------------------------------------------------- #
class DemoBroker(PaperBroker):
    """
    Sends real orders to the OKX DEMO matching engine.

    Exits are owned by the exchange: the entry order carries TP/SL as attached
    algo orders, so a stop fires intrabar instead of at the next hourly poll.
    The bot only reconciles.
    """

    def __init__(self, spec, equity: float, state_path: str, inst: str, api=None):
        super().__init__(spec, equity, state_path)
        self.inst = inst
        if api is None:
            import okx_demo
            api = okx_demo.from_env(demo=True)
        self.api = api
        self.meta = self.api.instrument(inst)
        self.api.set_leverage(inst, lever=int(spec.max_leverage), mgn_mode="cross")

    def contracts_for(self, qty_coin: float) -> float:
        raw = qty_coin / self.meta["ctVal"]
        step = self.meta["lotSz"]
        return round(round(raw / step) * step, 8)

    def open(self, side: str, price: float, stop: float, target: float, ts) -> dict:
        qty = position_size(self.s["equity"], price, stop, self.spec)
        contracts = self.contracts_for(qty)
        if contracts < self.meta["minSz"]:
            raise RuntimeError(
                f"size {contracts:g} contracts below min {self.meta['minSz']:g} "
                f"(need bigger account or wider stop)")
        self.api.market_entry(self.inst, side, contracts, stop, target, self.meta["tickSz"])
        pos = dict(side=side, entry=price, stop=stop, target=target,
                   qty=qty, contracts=contracts, opened_at=str(ts),
                   risk_cash=self.s["equity"] * self.spec.risk_pct)
        self.s["position"] = pos
        self.save()
        return pos

    def sync(self) -> dict | None:
        """Reconcile with the exchange. Returns a trade record when it closed us out."""
        pos = self.s.get("position")
        if not pos:
            return None
        if self.api.position_size_contracts(self.inst) > 0:
            return None

        exit_px, reason = self._infer_exit(pos)
        side = 1 if pos["side"] == "long" else -1
        gross = (exit_px - pos["entry"]) * side * pos["qty"]
        cost = self.spec.cost_bps / 1e4 * pos["qty"] * pos["entry"]
        pnl = gross - cost
        self.s["equity"] += pnl
        self.s["realized"] += pnl
        self.s["n_trades"] += 1
        self.s["wins"] += int(pnl > 0)
        rec = dict(t_in=pos["opened_at"], t_out=datetime.now(timezone.utc).isoformat(),
                   side=pos["side"], entry=pos["entry"], exit=exit_px, stop=pos["stop"],
                   target=pos["target"], qty=pos["qty"], pnl=pnl,
                   r=pnl / pos["risk_cash"] if pos["risk_cash"] else 0.0,
                   reason=reason, equity_after=self.s["equity"])
        self.s["position"] = None
        self.save()
        return rec

    def _infer_exit(self, pos: dict) -> tuple[float, str]:
        """Find the closing fill; fall back to stop/target inference."""
        try:
            fills = self.api.last_fills(self.inst, 20)
            close_side = "sell" if pos["side"] == "long" else "buy"
            px = [float(f["fillPx"]) for f in fills if f["side"] == close_side]
            if px:
                p = px[0]
                tol = abs(pos["target"] - pos["entry"]) * 0.02
                if abs(p - pos["target"]) <= tol:
                    return p, "target"
                if abs(p - pos["stop"]) <= tol:
                    return p, "stop"
                return p, "closed"
        except Exception:  # noqa: BLE001
            pass
        return pos["stop"], "stop"

    def check_exit(self, high: float, low: float, price: float):
        return None            # the exchange owns exits


# --------------------------------------------------------------------------- #
class LiveBroker:
    """
    Implement these four methods against your venue before running live.
    Nothing else in the bot needs to change.
    """

    def __init__(self, *a, **kw):
        raise NotImplementedError(
            "Live trading is not wired up. Implement LiveBroker.market_order / "
            "place_stop / place_target against your exchange, test on demo for "
            "at least 30 trades, then remove this guard."
        )


# --------------------------------------------------------------------------- #
def log(symbol: str, msg: str) -> None:
    line = f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z  {msg}"
    print(line, flush=True)
    with open(os.path.join(LOG_DIR, f"{symbol}.log"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def append_trade(symbol: str, rec: dict) -> None:
    p = os.path.join(LOG_DIR, f"{symbol}_trades.csv")
    df = pd.DataFrame([rec])
    df.to_csv(p, mode="a", header=not os.path.exists(p), index=False)


def trade_rows(symbol: str) -> pd.DataFrame:
    p = os.path.join(LOG_DIR, f"{symbol}_trades.csv")
    if not os.path.exists(p):
        return pd.DataFrame()
    try:
        return pd.read_csv(p)
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


def _record(symbol: str, broker) -> dict:
    """Win/loss record and streak, from the trade log."""
    d = trade_rows(symbol)
    n = len(d)
    wins = int((d["r"].astype(float) > 0).sum()) if n else 0
    streak, kind = 0, None
    if n:
        last = d["r"].astype(float).iloc[-1] > 0
        kind = "win" if last else "loss"
        for v in reversed(d["r"].astype(float).tolist()):
            if (v > 0) == last:
                streak += 1
            else:
                break
    return {"n": n, "wins": wins, "losses": n - wins,
            "win_rate": wins / n if n else 0.0,
            "streak": f"{streak} {kind}{'es' if streak > 1 and kind == 'loss' else 's' if streak > 1 else ''}"
                      if kind else "—",
            "expectancy": float(d["r"].astype(float).mean()) if n else 0.0}


def notify_entry(symbol: str, broker, pos: dict, price: float, chk: dict, candle) -> None:
    if not NOTIFY.enabled:
        return
    eq = broker.s["equity"]
    notional = pos["qty"] * price
    rr = abs(pos["target"] - pos["entry"]) / max(abs(pos["entry"] - pos["stop"]), 1e-9)
    NOTIFY.send(tg.msg_entry(dict(
        symbol=symbol, mode=CTX["mode"], side=pos["side"], entry=pos["entry"],
        stop=pos["stop"], target=pos["target"], qty=pos["qty"], notional=notional,
        leverage=notional / eq if eq else 0, leverage_set=CTX["leverage_set"],
        risk_cash=pos["risk_cash"], risk_pct=broker.spec.risk_pct,
        rr=rr, net_r=chk.get("net_r", 0.0), equity=eq, equity_after_open=eq,
        candle=str(candle),
    )))


def notify_exit(symbol: str, broker, rec: dict) -> None:
    if not NOTIFY.enabled:
        return
    r = _record(symbol, broker)
    eq_after = rec["equity_after"]
    NOTIFY.send(tg.msg_exit(dict(
        symbol=symbol, side=rec["side"], entry=rec["entry"], exit=rec["exit"],
        pnl=rec["pnl"], r=rec["r"], reason=rec["reason"], qty=rec["qty"],
        notional=rec["qty"] * rec["entry"], leverage_set=CTX["leverage_set"],
        equity_before=eq_after - rec["pnl"], equity=eq_after,
        t_in=rec["t_in"], t_out=rec["t_out"],
        wins=r["wins"], losses=r["losses"], win_rate=r["win_rate"],
        streak=r["streak"], expectancy=r["expectancy"],
    )))


# --------------------------------------------------------------------------- #
def tg_command(cmd: str, args: list[str]) -> str:
    """Answers /commands. Runs on the poll thread; only reads shared state."""
    symbol = CTX["symbol"]
    broker = CTX["broker"]
    feed = CTX["feed"]
    if broker is None:
        return "bot is still starting — try again in a few seconds"

    s = broker.s
    d = trade_rows(symbol)
    n = len(d)
    wins = int((d["r"].astype(float) > 0).sum()) if n else 0
    wr = (wins / n if n else
          (s.get("wins", 0) / s["n_trades"] if s.get("n_trades") else 0.0))
    exp = float(d["r"].astype(float).mean()) if n else None

    if cmd in ("start", "help"):
        return (
            "🤖 <b>K10 control</b>\n"
            f"{tg.rule()}\n"
            "/status — equity, open position, live P&amp;L\n"
            "/history — last 10 closed trades\n"
            "/stats — win rate, expectancy, drawdown\n"
            "/price — price, ATR, channel levels\n"
            "/pause — stop taking new entries\n"
            "/resume — allow entries again\n"
            "/risk 0.02 — change risk per trade\n"
            "/report — same as the CLI report"
        )

    if cmd == "status":
        price = feed.last_price()
        pos = s.get("position")
        out = dict(symbol=symbol, mode=CTX["mode"], price=price,
                   position=pos, paused=bool(s.get("paused")),
                   equity=s["equity"], start_equity=s["start_equity"],
                   n_trades=s.get("n_trades", 0), win_rate=wr, expectancy=exp,
                   realized=s.get("realized", 0.0),
                   next_check="next hourly close")
        if pos:
            side = 1 if pos["side"] == "long" else -1
            upnl = (price - pos["entry"]) * side * pos["qty"]
            span = abs(pos["target"] - pos["entry"])
            done = (price - pos["entry"]) * side
            out.update(
                upnl=upnl, upnl_r=upnl / pos["risk_cash"] if pos["risk_cash"] else 0,
                margin=pos["qty"] * pos["entry"] / max(CTX["leverage_set"], 1),
                to_tp=(pos["target"] - price) / price,
                to_sl=(pos["stop"] - price) / price,
                progress=done / span if span else 0,
            )
        return tg.msg_status(out)

    if cmd == "history":
        k = 10
        if args and args[0].isdigit():
            k = max(1, min(30, int(args[0])))
        if d.empty:
            return f"🧾 No closed trades yet for {tg.esc(symbol)}."
        rows = d.tail(k).to_dict("records")
        return tg.msg_history(rows, symbol)

    if cmd == "stats":
        if d.empty:
            return "📈 No closed trades yet."
        r = d["r"].astype(float)
        eq = d["equity_after"].astype(float)
        peak = eq.cummax()
        mdd = float((eq / peak - 1).min())
        gl = -d.loc[r <= 0, "pnl"].sum()
        return tg.msg_stats(dict(
            symbol=symbol, n=n, wins=wins, losses=n - wins, win_rate=wr,
            expectancy=exp, pf=float(d.loc[r > 0, "pnl"].sum() / gl) if gl > 0 else 0.0,
            total_r=float(r.sum()), avg_win=float(r[r > 0].mean()) if wins else 0.0,
            avg_loss=float(r[r <= 0].mean()) if n - wins else 0.0,
            equity=float(eq.iloc[-1]), start_equity=float(s["start_equity"]),
            max_dd=mdd, best=float(d["pnl"].max()), worst=float(d["pnl"].min()),
        ))

    if cmd == "price":
        import indicators as ind
        df = ind.add_all(feed.candles(300))
        px = float(df.close.iloc[-1])
        atr = float(df.atr14.iloc[-1])
        hi = float(df.high.iloc[-11:-1].max())
        lo = float(df.low.iloc[-11:-1].min())
        return (
            f"💹 <b>{tg.esc(symbol)}</b>\n{tg.rule()}\n"
            f"Last     <b>{tg.money(px)}</b>\n"
            f"ATR(14)  {tg.money(atr)}  ({atr/px*100:.2f}% of price)\n"
            f"10-bar high  {tg.money(hi)}   ({(hi-px)/px*100:+.2f}% away)\n"
            f"10-bar low   {tg.money(lo)}   ({(lo-px)/px*100:+.2f}% away)\n"
            f"{tg.rule()}\n"
            f"2×ATR stop would be {tg.money(px - 2*atr)} for a long"
        )

    if cmd == "pause":
        s["paused"] = True
        broker.save()
        return "⏸ Paused — no new entries. Open positions still managed."

    if cmd == "resume":
        s["paused"] = False
        broker.save()
        return "▶️ Resumed — entries active again."

    if cmd == "risk":
        if not args:
            return f"Risk is {tg.pct_raw(broker.spec.risk_pct)} per trade. Use /risk 0.015"
        try:
            v = float(args[0])
        except ValueError:
            return "Give a fraction, e.g. /risk 0.015"
        if v > 0.10:
            return "Refused: above 10% per trade is account suicide."
        broker.spec = dataclasses.replace(broker.spec, risk_pct=v)
        CTX["spec"] = broker.spec
        return f"✅ Risk set to {tg.pct_raw(v)} per trade (this run only)."

    if cmd == "report":
        lines = [f"📋 <b>Report</b> · {tg.esc(symbol)}", tg.rule(),
                 f"Trades   {n}", f"Win rate {tg.pct_raw(wr, 1)}",
                 (f"Expect.  {tg.signed(exp, 3)}R  (backtest +0.301R)" if exp is not None
                  else "Expect.  no closed trades yet"),
                 f"Equity   {tg.money(float(s['equity']))}"]
        if n < 30:
            lines.append(f"\n⚠️ {n} trades is not enough. Wait for 30.")
        return "\n".join(lines)

    return f"Unknown command /{cmd}. Try /help"


# --------------------------------------------------------------------------- #
def evaluate(symbol: str, feed: OKXFeed, broker: PaperBroker, dry: bool = True) -> None:
    spec = broker.spec

    # 0) demo mode: the exchange owns the exits, so reconcile before anything else
    if isinstance(broker, DemoBroker):
        try:
            rec = broker.sync()
        except Exception as e:  # noqa: BLE001
            log(symbol, f"SYNC ERROR {type(e).__name__}: {e}")
            rec = None
        if rec:
            append_trade(symbol, rec)
            notify_exit(symbol, broker, rec)
            log(symbol, f"CLOSE {rec['side']} @ {rec['exit']:.2f} ({rec['reason']}) "
                        f"pnl={rec['pnl']:+.2f} R={rec['r']:+.2f} eq={broker.s['equity']:.2f}")
            # fall through: a fresh breakout on the candle that just closed is allowed

    df = feed.candles(300)
    if len(df) < 60:
        log(symbol, "not enough candles")
        return

    last_ts = df.ts.iloc[-1]
    if broker.s.get("last_candle") == str(last_ts):
        return                                    # already processed this candle
    broker.s["last_candle"] = str(last_ts)

    price = feed.last_price()
    pos = broker.s["position"]

    # 1) manage an open position against the price we just observed
    if pos:
        # use the completed candle's range as the intrabar proxy
        hi, lo = float(df.high.iloc[-1]), float(df.low.iloc[-1])
        hit = broker.check_exit(hi, lo, price)
        if hit:
            rec = broker.close(hit[0], hit[1])
            append_trade(symbol, rec)
            notify_exit(symbol, broker, rec)
            log(symbol, f"CLOSE {rec['side']} @ {rec['exit']:.2f} ({hit[0]}) "
                        f"pnl={rec['pnl']:+.2f} R={rec['r']:+.2f} eq={broker.s['equity']:.2f}")
            return

    # 2) look for a new entry only when flat
    if not pos and not broker.s.get("paused"):
        sig = signal(df, spec)
        if sig:
            chk = risk_reward_check(sig["ref"], sig["stop"], sig["target"], sig["action"], spec.cost_bps)
            if not chk["ok"]:
                log(symbol, f"skip {sig['action']}: net R {chk['net_r']:.2f} too thin")
            else:
                p = broker.open(sig["action"], price, sig["stop"], sig["target"], last_ts)
                log(symbol, f"OPEN {p['side']} qty={p['qty']:.6f} @ {price:.2f} "
                            f"stop={p['stop']:.2f} target={p['target']:.2f} "
                            f"risk={p['risk_cash']:.2f} ({chk['net_r']:.2f}R net)")
                notify_entry(symbol, broker, p, price, chk, last_ts)
    broker.save()


def run_loop(symbol: str, equity: float, once: bool, risk: float | None = None,
             demo: bool = False, reset: bool = False, exchange: str = "okx") -> None:
    spec = SPECS[symbol]
    if risk is not None:
        spec = dataclasses.replace(spec, risk_pct=float(risk))

    api = None
    if exchange == "hl":
        import hl_demo
        inst = "BTC"                       # Hyperliquid names the perp by coin
        feed = hl_demo.HLFeed(inst, testnet=True)
        if demo:
            api = hl_demo.from_env(testnet=True)
    else:
        inst = "BTC-USDT-SWAP" if symbol == "BTCUSDT" else symbol.replace("USDT", "-USDT-SWAP")
        feed = OKXFeed(inst)

    state_path = os.path.join(STATE_DIR, f"{symbol}{'_demo' if demo else ''}.json")
    if reset and os.path.exists(state_path):
        os.remove(state_path)
        print(f"reset: cleared {state_path}")

    broker = DemoBroker(spec, equity, state_path, inst, api) if demo else PaperBroker(spec, equity, state_path)

    global NOTIFY
    NOTIFY = tg.Notifier.from_env()
    CTX.update(symbol=symbol, spec=spec, broker=broker, feed=feed,
               mode=("demo-" + exchange) if demo else "paper",
               leverage_set=int(spec.max_leverage))

    mode = ("DEMO-" + exchange.upper()) if demo else "PAPER"
    log(symbol, f"start mode={mode} equity={broker.s['equity']:.2f} "
                f"risk={spec.risk_pct*100:.2f}%/trade pos={broker.s['position']}")

    if NOTIFY.enabled:
        srv = tg.CommandServer(NOTIFY, tg_command)
        srv.start()
        NOTIFY.send(
            f"🤖 <b>K10 online</b> · {tg.esc(symbol)} · {mode.lower()}\n"
            f"{tg.rule()}\n"
            f"Equity   {tg.money(broker.s['equity'])}\n"
            f"Risk     {tg.pct_raw(spec.risk_pct)} per trade\n"
            f"Venue    {tg.esc(exchange)}\n"
            f"{tg.rule()}\n"
            f"/status /history /stats /price /pause /resume /help"
        )
    elif once:
        log(symbol, "telegram off (set TG_BOT_TOKEN and TG_CHAT_ID to enable)")

    err_count = 0
    while True:
        try:
            evaluate(symbol, feed, broker)
            err_count = 0
        except Exception as e:  # noqa: BLE001
            log(symbol, f"ERROR {type(e).__name__}: {e}")
            err_count += 1
            if NOTIFY.enabled and err_count in (1, 5, 20):
                NOTIFY.send(tg.msg_alert(dict(
                    symbol=symbol, title="Bot error",
                    body=f"{tg.esc(type(e).__name__)}: {tg.esc(str(e)[:300])}\n"
                         f"Consecutive failures: {err_count}")))
        if once:
            break
        # wake 20s after each hour boundary
        now = time.time()
        nxt = (now // 3600 + 1) * 3600 + 20
        time.sleep(max(20, nxt - now))


def check(symbol: str, equity: float, risk: float, exchange: str = "okx") -> None:
    """Pre-flight: credentials, balance, contract specs, and the size it would take."""
    spec = dataclasses.replace(SPECS[symbol], risk_pct=risk)

    if exchange == "hl":
        import hl_demo
        inst = "BTC"
        feed = hl_demo.HLFeed(inst, testnet=True)
        print(f"venue       Hyperliquid TESTNET  (no KYC, wallet auth)")
        api = hl_demo.from_env(testnet=True)
    else:
        import okx_demo
        inst = "BTC-USDT-SWAP" if symbol == "BTCUSDT" else symbol.replace("USDT", "-USDT-SWAP")
        feed = OKXFeed(inst)
        print(f"venue       OKX DEMO  (no KYC needed for demo keys)")
        api = okx_demo.from_env(demo=True)

    print(f"symbol      {symbol}  ({inst})")
    print(f"risk        {risk*100:.2f}% per trade")

    bal = api.balance_usdt()
    meta = api.instrument(inst)
    print(f"demo balance ${bal:,.2f}")
    print(f"contract    {meta['ctVal']:g} {meta['ctValCcy']}  lot step {meta['lotSz']:g}  "
          f"min {meta['minSz']:g} contracts")

    df = feed.candles(300)
    px = float(df.close.iloc[-1])
    sig = signal(df, spec)
    print(f"last price  ${px:,.2f}   ({len(df)} hourly bars)")
    if sig:
        qty = position_size(equity, px, sig["stop"], spec)
        contracts = qty / meta["ctVal"]
        contracts = round(round(contracts / meta["lotSz"]) * meta["lotSz"], 8)
        print(f"LIVE SIGNAL {sig['action']}  stop {sig['stop']:,.2f}  target {sig['target']:,.2f}")
        print(f"would send  {contracts:g} contracts = {qty:.6f} BTC "
              f"(notional ${qty*px:,.0f}, risk ${equity*risk:,.2f})")
        print(f"min allowed {meta['minSz']:g} contracts -> "
              f"{'OK' if contracts >= meta['minSz'] else 'TOO SMALL - need more equity'}")
    else:
        print("no signal on the last closed candle (normal - most hours are flat)")

    pos = api.position_size_contracts(inst)
    print(f"open position on exchange: {pos:g} contracts")


def report(symbol: str) -> None:
    """Summarise the trade log — the number that decides whether this is real."""
    p = os.path.join(LOG_DIR, f"{symbol}_trades.csv")
    if not os.path.exists(p):
        print(f"no trades yet at {p}")
        return
    d = pd.read_csv(p)
    if d.empty:
        print("trade log is empty")
        return
    r = d["r"].astype(float)
    wins = r > 0
    gl = -d.loc[~wins, "pnl"].sum()
    print(f"trades        {len(d)}")
    print(f"win rate      {wins.mean()*100:.1f}%")
    print(f"expectancy    {r.mean():+.3f}R   (backtest: +0.301R)")
    print(f"avg win       {r[wins].mean():+.2f}R")
    print(f"avg loss      {r[~wins].mean():+.2f}R")
    print(f"profit factor {d.loc[wins,'pnl'].sum()/gl:.2f}" if gl > 0 else "profit factor  n/a")
    print(f"total R       {r.sum():+.1f}R")
    print(f"equity        ${float(d['equity_after'].iloc[-1]):,.2f}")
    ex = {str(k): int(v) for k, v in d["reason"].value_counts().items()}
    print(f"exits         {ex}")
    if len(d) < 30:
        print(f"\nNOTE: {len(d)} trades is not enough. Wait for 30.")


def replay(symbol: str, n: int = 3, send: bool = False) -> None:
    """Render the real message format from historical trades — no waiting needed."""
    global NOTIFY
    NOTIFY = tg.Notifier.from_env() if send else tg.Notifier.disabled()

    path = os.path.join(HERE, "..", "out", "wf_trades_BTC.csv")
    if not os.path.exists(path):
        print(f"no walk-forward trades at {path}")
        return
    d = pd.read_csv(path).tail(n)
    equity = 1000.0
    spec = SPECS[symbol]
    wins = losses = 0
    rs: list[float] = []
    print(f"replaying {len(d)} trades at {tg.pct_raw(spec.risk_pct)} risk\n")

    for _, row in d.iterrows():
        raw_side = row["side"]
        side = (raw_side if isinstance(raw_side, str)
                else ("long" if float(raw_side) > 0 else "short"))
        notional = equity * 1.37
        entry = float(row["entry"])
        stop_px, target_px = float(row["stop"]), float(row["target"])
        qty = notional / entry
        risk_cash = equity * spec.risk_pct
        chk = risk_reward_check(entry, stop_px, target_px, side, spec.cost_bps)
        NOTIFY.send(tg.msg_entry(dict(
            symbol=symbol, mode="replay", side=side, entry=entry,
            stop=stop_px, target=target_px, qty=qty,
            notional=notional, leverage=1.37, leverage_set=10,
            risk_cash=risk_cash, risk_pct=spec.risk_pct,
            rr=chk["gross_r"], net_r=chk["net_r"],
            equity=equity, equity_after_open=equity, candle=str(row["t_in"])[:16],
        )))
        pnl = float(row["r"]) * risk_cash
        equity += pnl
        rs.append(float(row["r"]))
        wins += int(float(row["r"]) > 0)
        losses += int(float(row["r"]) <= 0)
        streak = 0
        for v in reversed(rs):
            if (v > 0) == (rs[-1] > 0):
                streak += 1
            else:
                break
        kind = "win" if rs[-1] > 0 else "loss"
        NOTIFY.send(tg.msg_exit(dict(
            symbol=symbol, side=side, entry=entry, exit=float(row["exit"]),
            pnl=pnl, r=float(row["r"]), reason=row["reason"], qty=qty,
            notional=notional, leverage_set=10,
            equity_before=equity - pnl, equity=equity,
            t_in=row["t_in"], t_out=row["t_out"],
            wins=wins, losses=losses,
            win_rate=wins / max(wins + losses, 1),
            streak=f"{streak} {kind}{'s' if streak > 1 else ''}",
            expectancy=sum(rs) / len(rs),
        )))
    print(f"\nfinal equity ${equity:,.2f}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="BTCUSDT", choices=list(SPECS))
    ap.add_argument("--equity", type=float, default=1000)
    ap.add_argument("--risk", type=float, default=None,
                    help="fraction of equity per trade, e.g. 0.02 for 2%%")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--exchange", default="okx", choices=["okx", "hl"],
                    help="okx = OKX demo, hl = Hyperliquid testnet (no KYC)")
    ap.add_argument("--demo", action="store_true",
                    help="send real orders to the demo/testnet account (needs credentials)")
    ap.add_argument("--check", action="store_true",
                    help="verify credentials + sizing, place nothing")
    ap.add_argument("--reset", action="store_true",
                    help="wipe saved state and start from --equity")
    ap.add_argument("--report", action="store_true",
                    help="summarise the trade log and exit")
    ap.add_argument("--replay", nargs="?", const=3, type=int, metavar="N",
                    help="preview N messages from historical trades, then exit")
    ap.add_argument("--send", action="store_true",
                    help="with --replay, actually send to Telegram")
    ap.add_argument("--paper", action="store_true", default=True)
    a = ap.parse_args()

    risk = a.risk if a.risk is not None else SPECS[a.symbol].risk_pct
    import okx_demo
    import hl_demo
    try:
        if a.replay is not None:
            replay(a.symbol, a.replay, a.send)
            return
        if a.report:
            report(a.symbol)
            return
        if a.check:
            check(a.symbol, a.equity, risk, a.exchange)
            return
        run_loop(a.symbol, a.equity, a.once, risk, a.demo, a.reset, a.exchange)
    except (okx_demo.OKXError, hl_demo.HLError) as e:
        print(f"\nSETUP PROBLEM\n{e}\n")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
