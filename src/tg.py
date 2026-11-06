"""
Telegram notifications + remote control for the K10 bot.

Two pieces:
  Notifier       -- sends messages. Falls back to printing on the console when
                    no token is configured, so nothing breaks without Telegram.
  CommandServer  -- long-polls getUpdates in a daemon thread and dispatches
                    /commands to your handler.

Setup:
  export TG_BOT_TOKEN="123456:ABC..."
  export TG_CHAT_ID="123456789"

If TG_CHAT_ID is unset, send the bot any message -- the chat id is printed once
so you can paste it. Nothing is ever sent to a chat that is not TG_CHAT_ID.
"""

from __future__ import annotations

import html
import os
import re
import threading
import time

import requests

API = "https://api.telegram.org/bot{token}/{method}"


def esc(s) -> str:
    return html.escape(str(s), quote=False)


# --------------------------------------------------------------------------- #
# formatting helpers
# --------------------------------------------------------------------------- #
def money(x: float, dec: int = 2) -> str:
    return f"${x:,.{dec}f}"


def signed(x: float, dec: int = 2) -> str:
    return f"{x:+,.{dec}f}"


def smoney(x: float, dec: int = 2) -> str:
    """Signed currency: +$78.20 / -$15.63"""
    return ("+" if x >= 0 else "−") + f"${abs(x):,.{dec}f}"


def pct(x: float, dec: int = 2) -> str:
    return f"{x*100:+.{dec}f}%"


def pct_raw(x: float, dec: int = 2) -> str:
    return f"{x*100:.{dec}f}%"


def held(t_in, t_out=None) -> str:
    """Human duration between two timestamps, tolerant of strings."""
    try:
        import pandas as pd
        a = pd.Timestamp(t_in)
        b = pd.Timestamp(t_out) if t_out else pd.Timestamp.now(tz="UTC")
        if a.tzinfo is None:
            a = a.tz_localize("UTC")
        if b.tzinfo is None:
            b = b.tz_localize("UTC")
        secs = max((b - a).total_seconds(), 0)
    except Exception:  # noqa: BLE001
        return "?"
    if secs < 3600:
        return f"{secs/60:.0f}m"
    if secs < 86400:
        return f"{secs/3600:.1f}h"
    return f"{secs/86400:.1f}d"


def rule() -> str:
    return "━━━━━━━━━━━━━━━━━━"


def bar(frac: float, width: int = 12) -> str:
    """Progress from stop (0.0) to target (1.0)."""
    frac = max(0.0, min(1.0, frac))
    n = int(round(frac * width))
    return "▓" * n + "░" * (width - n)


# --------------------------------------------------------------------------- #
class Notifier:
    def __init__(self, token: str = "", chat_id: str = "", quiet_hours: bool = False):
        self.token = (token or "").strip()
        self.chat_id = str(chat_id or "").strip()
        self.enabled = bool(self.token and self.chat_id)
        self.session = requests.Session()
        self.last_error: str | None = None
        self._lock = threading.Lock()
        self._last_send = 0.0

    @classmethod
    def from_env(cls) -> "Notifier":
        return cls(os.environ.get("TG_BOT_TOKEN", ""), os.environ.get("TG_CHAT_ID", ""))

    @classmethod
    def disabled(cls) -> "Notifier":
        return cls()

    # -- transport -------------------------------------------------------- #
    def send(self, text: str, silent: bool = False) -> bool:
        """Never raises. Falls back to stdout when Telegram is not configured."""
        if not self.enabled:
            print("\n" + html.unescape(re.sub(r"<[^>]+>", "", text)) + "\n", flush=True)
            return False
        try:
            with self._lock:
                gap = time.time() - self._last_send
                if gap < 1.05:                       # stay well inside the rate limit
                    time.sleep(1.05 - gap)
                r = self.session.post(
                    API.format(token=self.token, method="sendMessage"),
                    json={"chat_id": self.chat_id, "text": text[:4000],
                          "parse_mode": "HTML",
                          "disable_notification": silent,
                          "disable_web_page_preview": True},
                    timeout=20,
                )
                self._last_send = time.time()
            if r.status_code != 200:
                self.last_error = f"{r.status_code} {r.text[:200]}"
                print(f"TG SEND FAILED {self.last_error}", flush=True)
                return False
            return True
        except Exception as e:  # noqa: BLE001
            self.last_error = f"{type(e).__name__}: {e}"
            print(f"TG SEND ERROR {self.last_error}", flush=True)
            return False

    def whoami(self) -> str:
        if not self.token:
            return "no token"
        r = self.session.get(API.format(token=self.token, method="getMe"), timeout=15)
        if r.status_code != 200:
            return f"bad token: {r.status_code} {r.text[:120]}"
        d = r.json()["result"]
        return f"@{d.get('username')} ({d.get('first_name')})"


# --------------------------------------------------------------------------- #
# message builders -- every one returns HTML
# --------------------------------------------------------------------------- #
def msg_entry(d: dict) -> str:
    side = d["side"].upper()
    icon = "🟢" if side == "LONG" else "🔴"
    notional = d["notional"]
    margin = notional / max(d.get("leverage_set", 1), 1)
    stop_pct = (d["stop"] - d["entry"]) / d["entry"]
    tp_pct = (d["target"] - d["entry"]) / d["entry"]
    return (
        f"{icon} <b>{side} {esc(d['symbol'])}</b> · {esc(d['mode'])}\n"
        f"{rule()}\n"
        f"Entry    <b>{money(d['entry'])}</b>\n"
        f"Stop     {money(d['stop'])}  ({pct(stop_pct)})\n"
        f"Target   {money(d['target'])}  ({pct(tp_pct)})\n"
        f"{rule()}\n"
        f"Size     <b>{d['qty']:.6f} BTC</b>\n"
        f"Notional {money(notional, 0)}  ({d['leverage']:.2f}× lev)\n"
        f"Margin   {money(margin)} required\n"
        f"Risk     <b>{money(d['risk_cash'])}</b> ({pct_raw(d['risk_pct'])}) to stop\n"
        f"R:R      {d['rr']:.2f}  ·  net {d['net_r']:.2f}R after costs\n"
        f"{rule()}\n"
        f"Equity   {money(d['equity'])}\n"
        f"Candle   {esc(d['candle'])}"
    )


def msg_exit(d: dict) -> str:
    win = d["pnl"] > 0
    icon = "✅" if win else "❌"
    reason = d["reason"].upper()
    emoji = {"TARGET": "🎯", "STOP": "🛑"}.get(reason, "⚪️")
    notional = d.get("notional") or (d["qty"] * d["entry"])
    margin = notional / max(d.get("leverage_set", 1), 1)
    on_margin = d["pnl"] / margin if margin else 0.0
    return (
        f"{icon} <b>{emoji} {reason}</b> · {d['side'].upper()} {esc(d['symbol'])}\n"
        f"{rule()}\n"
        f"Exit     <b>{money(d['exit'])}</b>\n"
        f"Entry    {money(d['entry'])}\n"
        f"{rule()}\n"
        f"P&amp;L      <b>{smoney(d['pnl'])}</b>   ({signed(d['r'])}R)\n"
        f"On margin {pct(on_margin, 1)}\n"
        f"Equity   {money(d['equity_before'])} → <b>{money(d['equity'])}</b>"
        f"  ({pct(d['equity']/d['equity_before'] - 1)})\n"
        f"Held     {held(d['t_in'], d['t_out'])}\n"
        f"{rule()}\n"
        f"Record   {d['wins']}W / {d['losses']}L  ·  {pct_raw(d['win_rate'], 1)} win\n"
        f"Streak   {esc(d['streak'])}\n"
        f"Expect.  {signed(d['expectancy'], 3)}R  (backtest +0.301R)"
    )


def msg_status(d: dict) -> str:
    out = [f"📊 <b>{esc(d['symbol'])}</b> · {esc(d['mode'])}"]
    if d.get("paused"):
        out.append("⏸ <b>PAUSED</b> — no new entries")
    out.append(rule())
    out.append(f"Price    <b>{money(d['price'])}</b>")
    pos = d.get("position")
    if pos:
        frac = d["progress"]
        out += [
            rule(),
            f"<b>{pos['side'].upper()}</b> {pos['qty']:.6f} @ {money(pos['entry'])}",
            f"P&amp;L      <b>{smoney(d['upnl'])}</b>  ({signed(d['upnl_r'])}R)"
            f"  {pct(d['upnl'] / d['margin'], 1)} on margin",
            f"Target   {money(pos['target'])}   {d['to_tp']*100:+.2f}% away",
            f"Stop     {money(pos['stop'])}   {d['to_sl']*100:+.2f}% away",
            f"{bar(frac)}  {frac*100:.0f}% of the way to target",
            f"Held     {held(pos.get('opened_at'))}",
        ]
    else:
        out.append("No open position — waiting for a breakout.")
    out += [
        rule(),
        f"Equity   <b>{money(d['equity'])}</b>  (start {money(d['start_equity'])})",
        f"Trades   {d['n_trades']}  ·  {pct_raw(d['win_rate'], 1)} win"
        + (f"  ·  {signed(d['expectancy'], 3)}R avg" if d.get("expectancy") is not None else ""),
        f"Realised {smoney(d['realized'])}",
        f"Next     {esc(d['next_check'])}",
    ]
    return "\n".join(out)


def msg_history(rows: list[dict], symbol: str) -> str:
    if not rows:
        return f"🧾 No closed trades yet for {esc(symbol)}."
    lines = [f"🧾 <b>Last {len(rows)} trades</b> · {esc(symbol)}", rule()]
    for r in rows:
        icon = "✅" if float(r["pnl"]) > 0 else "❌"
        t = str(r["t_out"])[:10]
        lines.append(
            f"{icon} {t}  {r['side'].upper():<5} {signed(float(r['r']), 2)}R  "
            f"{smoney(float(r['pnl']))}  {str(r['reason'])[:6]}"
        )
    lines.append(rule())
    return "\n".join(lines)


def msg_stats(d: dict) -> str:
    if not d.get("n"):
        return "📈 No closed trades yet."
    return (
        f"📈 <b>Performance</b> · {esc(d['symbol'])}\n"
        f"{rule()}\n"
        f"Trades      {d['n']}   ({d['wins']}W / {d['losses']}L)\n"
        f"Win rate    {pct_raw(d['win_rate'], 1)}\n"
        f"Expectancy  <b>{signed(d['expectancy'], 3)}R</b>   (backtest +0.301R)\n"
        f"Profit fact {d['pf']:.2f}\n"
        f"Total R     {signed(d['total_r'], 1)}R\n"
        f"Avg win     {signed(d['avg_win'], 2)}R\n"
        f"Avg loss    {signed(d['avg_loss'], 2)}R\n"
        f"{rule()}\n"
        f"Equity      {money(d['start_equity'])} → <b>{money(d['equity'])}</b>\n"
        f"Return      {pct(d['equity']/d['start_equity'] - 1)}\n"
        f"Max DD      {d['max_dd']*100:.1f}%\n"
        f"Best        {smoney(d['best'])}   Worst {smoney(d['worst'])}"
    )


def msg_alert(d: dict) -> str:
    return (
        f"⚠️ <b>{esc(d['title'])}</b> · {esc(d['symbol'])}\n"
        f"{rule()}\n"
        f"{d['body']}"
    )


# --------------------------------------------------------------------------- #
class CommandServer(threading.Thread):
    """Long-polls Telegram and dispatches /commands. Daemon: dies with the bot."""

    def __init__(self, notifier: Notifier, handler):
        super().__init__(daemon=True, name="tg-commands")
        self.n = notifier
        self.handler = handler
        self.offset: int | None = None
        self._stop = threading.Event()
        self._announced_chat = False

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        if not self.n.token:
            return
        url = API.format(token=self.n.token, method="getUpdates")
        while not self._stop.is_set():
            try:
                r = self.n.session.get(
                    url,
                    params={"timeout": 25, "offset": self.offset,
                            "allowed_updates": '["message"]'},
                    timeout=35,
                )
                if r.status_code == 409:
                    print("TG: another process is polling this bot — commands off", flush=True)
                    return
                if r.status_code != 200:
                    time.sleep(5)
                    continue
                for upd in r.json().get("result", []):
                    self.offset = int(upd["update_id"]) + 1
                    msg = upd.get("message") or {}
                    chat = str((msg.get("chat") or {}).get("id", ""))
                    text = (msg.get("text") or "").strip()

                    if not self.n.chat_id:
                        if not self._announced_chat:
                            print(f"\nTG: chat id is {chat} — set TG_CHAT_ID={chat}\n", flush=True)
                            self._announced_chat = True
                        continue
                    if chat != self.n.chat_id:
                        continue                       # ignore everyone else
                    if not text.startswith("/"):
                        continue

                    cmd = text.split()[0][1:].split("@")[0].lower()
                    args = text.split()[1:]
                    try:
                        reply = self.handler(cmd, args)
                    except Exception as e:  # noqa: BLE001
                        reply = f"⚠️ command failed: {esc(type(e).__name__)}: {esc(e)}"
                    if reply:
                        self.n.send(reply)
            except requests.exceptions.ReadTimeout:
                continue
            except Exception as e:  # noqa: BLE001
                print(f"TG poll error: {type(e).__name__}: {e}", flush=True)
                time.sleep(5)


# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Telegram layer self-test")
    ap.add_argument("--send", action="store_true", help="send a test message")
    a = ap.parse_args()

    n = Notifier.from_env()
    print(f"token     {'set' if n.token else 'MISSING (TG_BOT_TOKEN)'}")
    print(f"chat id   {n.chat_id or 'MISSING (TG_CHAT_ID)'}")
    if n.token:
        print(f"bot       {n.whoami()}")

    demo = dict(symbol="BTCUSDT", mode="paper", side="long", entry=75653.0,
                stop=74550.77, target=80061.92, qty=0.01815, notional=1373.1,
                leverage=1.37, leverage_set=10, risk_cash=20.0, risk_pct=0.02,
                rr=4.0, net_r=3.94, equity=1000.0, equity_after_open=1000.0,
                candle="2026-11-06 08:00 UTC")
    print("\n--- entry preview ---")
    print(msg_entry(demo))

    if a.send:
        print("\nsending previews...")
        n.send(msg_entry(demo))
        n.send(msg_exit(dict(demo, exit=80061.92, pnl=78.2, r=3.91, reason="target",
                             equity_before=1000.0, equity=1078.2,
                             t_in="2026-11-06 08:00", t_out="2026-11-07 02:00",
                             wins=12, losses=31, win_rate=0.279,
                             streak="1 win", expectancy=0.284)))
        print(f"sent: {n.last_error or 'ok'}")
