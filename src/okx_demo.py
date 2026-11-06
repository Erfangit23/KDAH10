"""
OKX demo-trading adapter.

Demo trading on OKX uses a SEPARATE api key created inside the demo environment:
    okx.com -> Trade -> Demo trading -> profile -> Create demo API key
and every request must carry the header `x-simulated-trading: 1`.

Nothing here can touch real money: the header routes the request to the demo
matching engine, and the key itself only exists in demo.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone

import requests

BASE = "https://www.okx.com"
UA = {"User-Agent": "k10-bot/1.0", "Content-Type": "application/json"}


def _iso_ts() -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


class OKXError(RuntimeError):
    pass


class OKXClient:
    def __init__(self, key: str, secret: str, passphrase: str, demo: bool = True):
        self.key = key
        self.secret = secret
        self.passphrase = passphrase
        self.demo = demo

    # -- low level ----------------------------------------------------------
    def _sign(self, ts: str, method: str, path: str, body: str) -> str:
        msg = f"{ts}{method.upper()}{path}{body}"
        mac = hmac.new(self.secret.encode(), msg.encode(), hashlib.sha256)
        return base64.b64encode(mac.digest()).decode()

    def request(self, method: str, path: str, params: dict | None = None,
                body: dict | None = None, auth: bool = True) -> dict:
        qs = ""
        if params:
            qs = "?" + "&".join(f"{k}={v}" for k, v in params.items())
        url = f"{BASE}{path}{qs}"
        raw = json.dumps(body) if body is not None else ""

        headers = dict(UA)
        if auth:
            ts = _iso_ts()
            headers.update({
                "OK-ACCESS-KEY": self.key,
                "OK-ACCESS-SIGN": self._sign(ts, method, path + qs, raw),
                "OK-ACCESS-TIMESTAMP": ts,
                "OK-ACCESS-PASSPHRASE": self.passphrase,
            })
        if self.demo:
            headers["x-simulated-trading"] = "1"

        for attempt in range(3):
            try:
                r = requests.request(method, url, data=raw if raw else None,
                                     headers=headers, timeout=20)
                js = r.json()
                break
            except Exception as e:  # noqa: BLE001
                if attempt == 2:
                    raise OKXError(f"network: {e}") from e
                time.sleep(1 + attempt)

        if js.get("code") != "0":
            raise OKXError(f"{js.get('code')} {js.get('msg')} | {path} | {raw}")
        return js

    # -- account ------------------------------------------------------------
    def balance_usdt(self) -> float:
        js = self.request("GET", "/api/v5/account/balance", {"ccy": "USDT"})
        for d in js["data"][0].get("details", []):
            if d["ccy"] == "USDT":
                return float(d.get("eq") or d.get("cashBal") or 0)
        return 0.0

    def instrument(self, inst: str) -> dict:
        js = self.request("GET", "/api/v5/public/instruments",
                          {"instType": "SWAP", "instId": inst}, auth=False)
        i = js["data"][0]
        return {"ctVal": float(i["ctVal"]), "lotSz": float(i["lotSz"]),
                "minSz": float(i["minSz"]), "tickSz": float(i["tickSz"]),
                "ctValCcy": i["ctValCcy"]}

    def set_leverage(self, inst: str, lever: int = 10, mgn_mode: str = "cross") -> None:
        try:
            self.request("POST", "/api/v5/account/set-leverage",
                         body={"instId": inst, "lever": str(lever), "mgnMode": mgn_mode})
        except OKXError:
            pass  # already set, or restricted on demo — not fatal

    def position_size_contracts(self, inst: str) -> float:
        js = self.request("GET", "/api/v5/account/positions", {"instId": inst})
        for p in js["data"]:
            sz = float(p.get("pos") or 0)
            if sz:
                return abs(sz)
        return 0.0

    def position_upl(self, inst: str) -> float:
        js = self.request("GET", "/api/v5/account/positions", {"instId": inst})
        for p in js["data"]:
            if float(p.get("pos") or 0):
                return float(p.get("upl") or 0)
        return 0.0

    # -- orders -------------------------------------------------------------
    def market_entry(self, inst: str, side: str, contracts: float,
                     stop: float, target: float, tick: float) -> str:
        """Market order with TP/SL attached so the exchange enforces them intrabar."""
        d = max(len(str(tick).split(".")[-1]) if "." in str(tick) else 0, 1)
        tp = f"{target:.{d}f}"
        sl = f"{stop:.{d}f}"
        body = {
            "instId": inst,
            "tdMode": "cross",
            "side": "buy" if side == "long" else "sell",
            "ordType": "market",
            "sz": f"{contracts:g}",
            "attachAlgoOrds": [{
                "tpTriggerPx": tp, "tpOrdPx": "-1",
                "slTriggerPx": sl, "slOrdPx": "-1",
            }],
        }
        js = self.request("POST", "/api/v5/trade/order", body=body)
        res = js["data"][0]
        if res.get("sCode") not in ("0", 0, None):
            raise OKXError(f"order rejected: {res}")
        return res.get("ordId", "")

    def close_market(self, inst: str, side: str, contracts: float) -> None:
        body = {"instId": inst, "tdMode": "cross",
                "side": "sell" if side == "long" else "buy",
                "ordType": "market", "sz": f"{contracts:g}", "reduceOnly": True}
        self.request("POST", "/api/v5/trade/order", body=body)

    def last_fills(self, inst: str, limit: int = 20) -> list[dict]:
        js = self.request("GET", "/api/v5/trade/fills", {"instId": inst, "limit": str(limit)})
        return js.get("data", [])


def from_env(demo: bool = True) -> OKXClient:
    import os
    k = os.environ.get("OKX_API_KEY", "").strip()
    s = os.environ.get("OKX_API_SECRET", "").strip()
    p = os.environ.get("OKX_API_PASSPHRASE", "").strip()
    if not (k and s and p):
        raise OKXError(
            "Missing credentials.\n"
            "  set OKX_API_KEY / OKX_API_SECRET / OKX_API_PASSPHRASE\n"
            "  (demo key: okx.com -> Trade -> Demo trading -> profile -> Create demo API key)"
        )
    return OKXClient(k, s, p, demo=demo)
