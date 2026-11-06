"""
Hyperliquid adapter for the K10 bot.

Why this exists: every centralised exchange now requires identity verification
before it will give you trade-enabled API keys. Hyperliquid is a perp DEX --
authentication is a wallet signature, so there is no account, no signup and no
KYC at any stage, on testnet or mainnet.

Drop-in replacement for okx_demo.OKXClient: same method names, so DemoBroker in
bot.py works unchanged.

    from_env()             -> testnet client (fake money, real order book)
    from_env(testnet=False)-> mainnet client (real money)

Credentials, from environment:
    HL_PRIVATE_KEY      wallet private key (0x...) that signs orders
    HL_ACCOUNT_ADDRESS  optional -- the wallet that HOLDS the funds. Set this
                        when HL_PRIVATE_KEY is an approved API/agent wallet
                        rather than the main wallet.

Safety: mainnet is refused unless HL_ALLOW_MAINNET=yes is set, so a typo in a
flag cannot spend real money.
"""

from __future__ import annotations

import os
import time
from decimal import Decimal, ROUND_DOWN

import pandas as pd
import requests

# The SDK appends "/info" and "/exchange" itself, so it wants the ROOT url.
# Raw feed calls need the full path.
ROOT_TEST = "https://api.hyperliquid-testnet.xyz"
ROOT_MAIN = "https://api.hyperliquid.xyz"
INFO_TEST = ROOT_TEST + "/info"
INFO_MAIN = ROOT_MAIN + "/info"

MIN_NOTIONAL = 10.0          # HL rejects orders below $10
MAX_DECIMALS = 6             # perp price decimals
SIG_FIGS = 5                 # perp prices carry at most 5 significant figures


class HLError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# rounding helpers -- HL rejects anything that is not exactly representable
# --------------------------------------------------------------------------- #
def round_size(sz: float, sz_decimals: int) -> float:
    q = Decimal(1).scaleb(-sz_decimals)
    return float(Decimal(str(sz)).quantize(q, rounding=ROUND_DOWN))


def round_px(px: float) -> float:
    """Max 5 significant figures and max 6 decimals, per HL's wire rules."""
    if px <= 0:
        return px
    d = max(0, min(MAX_DECIMALS, SIG_FIGS - 1 - int(f"{px:.10e}".split("e")[1])))
    q = Decimal(1).scaleb(-d)
    return float(Decimal(str(px)).quantize(q, rounding=ROUND_DOWN))


# --------------------------------------------------------------------------- #
class HLFeed:
    """Public market data. No wallet, no credentials."""

    def __init__(self, coin: str = "BTC", testnet: bool = False):
        self.coin = coin
        self.url = INFO_TEST if testnet else INFO_MAIN

    def _post(self, payload: dict, timeout: int = 20) -> dict:
        r = requests.post(self.url, json=payload, timeout=timeout)
        r.raise_for_status()
        return r.json()

    def candles(self, limit: int = 300) -> pd.DataFrame:
        now = int(time.time() * 1000)
        start = now - (limit + 5) * 3_600_000
        js = self._post({"type": "candleSnapshot",
                         "req": {"coin": self.coin, "interval": "1h", "startTime": start}})
        if not isinstance(js, list) or not js:
            raise RuntimeError(f"HL feed returned no candles for {self.coin}")

        rows = []
        for c in js:
            ts = int(c["t"])
            if ts + 3_600_000 > now:          # still forming -> drop
                continue
            rows.append([ts, float(c["o"]), float(c["h"]),
                         float(c["l"]), float(c["c"]), float(c["v"])])
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
        df["ts"] = pd.to_datetime(df.ts, unit="ms", utc=True)
        return df.sort_values("ts").reset_index(drop=True).tail(limit).reset_index(drop=True)

    def last_price(self) -> float:
        js = self._post({"type": "allMids"})
        return float(js[self.coin])


# --------------------------------------------------------------------------- #
class HLClient:
    """
    Same surface as okx_demo.OKXClient.

    'contracts' are coin units here (ctVal = 1), so position_size_contracts()
    returns the size in BTC directly.
    """

    def __init__(self, private_key: str, account_address: str | None = None,
                 testnet: bool = True, slippage: float = 0.01):
        try:
            from eth_account import Account
            from hyperliquid.exchange import Exchange
            from hyperliquid.info import Info
        except ImportError as e:  # noqa: BLE001
            raise HLError("missing dependency: pip install hyperliquid-python-sdk") from e

        if not private_key.startswith("0x"):
            private_key = "0x" + private_key

        self.wallet = Account.from_key(private_key)
        self.account = account_address or self.wallet.address
        self.testnet = testnet
        self.slippage = slippage

        url_info = ROOT_TEST if testnet else ROOT_MAIN
        url_ex = ROOT_TEST if testnet else ROOT_MAIN
        self.info = Info(url_info, skip_ws=True)
        self.ex = Exchange(self.wallet, url_ex, account_address=self.account)

    # -- account ---------------------------------------------------------- #
    def balance_usdt(self) -> float:
        st = self.info.user_state(self.account)
        return float(st["marginSummary"]["accountValue"])

    def is_funded(self) -> bool:
        return self.balance_usdt() > 0

    def set_leverage(self, coin: str, lever: int = 10, mgn_mode: str = "cross") -> None:
        r = self.ex.update_leverage(int(lever), coin, is_cross=(mgn_mode == "cross"))
        if r.get("status") != "ok":
            raise HLError(f"set_leverage failed: {r}")

    # -- instruments ------------------------------------------------------ #
    def instrument(self, coin: str) -> dict:
        meta = self.info.meta()
        uni = {u["name"]: u for u in meta["universe"]}
        if coin not in uni:
            raise HLError(f"{coin} not listed on Hyperliquid")
        u = uni[coin]
        szd = int(u["szDecimals"])
        px = self.last_price(coin)
        lot = 10 ** -szd
        min_sz = max(lot, round_size(MIN_NOTIONAL / px, szd) + lot)
        return {
            "instId": coin,
            "ctVal": 1.0,               # 1 contract == 1 coin
            "ctValCcy": coin,
            "lotSz": lot,
            "minSz": min_sz,
            "tickSz": 10 ** -(max(0, SIG_FIGS - 1 - len(str(int(px))))),
            "maxLeverage": int(u.get("maxLeverage", 10)),
            "szDecimals": szd,
        }

    def last_price(self, coin: str) -> float:
        return float(self.info.all_mids()[coin])

    # -- positions -------------------------------------------------------- #
    def position_size_contracts(self, coin: str) -> float:
        st = self.info.user_state(self.account)
        for p in st.get("assetPositions", []):
            pos = p["position"]
            if pos["coin"] == coin:
                return abs(float(pos["szi"]))
        return 0.0

    def position_upl(self, coin: str) -> float:
        st = self.info.user_state(self.account)
        for p in st.get("assetPositions", []):
            pos = p["position"]
            if pos["coin"] == coin:
                return float(pos.get("unrealizedPnl", 0.0))
        return 0.0

    def last_fills(self, coin: str, limit: int = 20) -> list[dict]:
        fills = self.info.user_fills(self.account)
        out = []
        for f in fills:
            if f.get("coin") != coin:
                continue
            out.append({"fillPx": float(f["px"]),
                        "side": "buy" if f["side"] == "B" else "sell",
                        "sz": float(f["sz"]),
                        "ts": int(f["time"])})
            if len(out) >= limit:
                break
        return out

    # -- orders ----------------------------------------------------------- #
    def market_entry(self, coin: str, side: str, contracts: float,
                     stop: float, target: float, tick_sz: float | None = None) -> dict:
        """Market entry, then TP and SL as a position-linked trigger pair."""
        is_buy = side == "long"
        meta = self.instrument(coin)
        sz = round_size(contracts, meta["szDecimals"])
        if sz <= 0:
            raise HLError("size rounds to zero")

        r = self.ex.market_open(coin, is_buy, sz, slippage=self.slippage)
        if r.get("status") != "ok":
            raise HLError(f"entry rejected: {r}")

        statuses = (r.get("response", {}).get("data", {}) or {}).get("statuses", [])
        if any(isinstance(s, dict) and "error" in s for s in statuses):
            raise HLError(f"entry rejected: {statuses}")

        filled = self._entry_fill_price(r, coin)
        try:
            self._place_tpsl(coin, is_buy, sz, stop, target, meta["szDecimals"])
        except Exception:
            # never leave a naked position: flatten immediately, then surface it
            try:
                self.ex.market_close(coin, sz=sz)
            finally:
                raise
        return {"fill": filled, "sz": sz}

    def _entry_fill_price(self, resp: dict, coin: str) -> float | None:
        try:
            for st in resp["response"]["data"]["statuses"]:
                if "filled" in st:
                    return float(st["filled"]["avgPx"])
        except Exception:  # noqa: BLE001
            pass
        try:
            return self.last_price(coin)
        except Exception:  # noqa: BLE001
            return None

    def _place_tpsl(self, coin: str, was_buy: bool, sz: float,
                    stop: float, target: float, sz_decimals: int) -> dict:
        """Both legs in one grouped action so a cancel of one cancels the other."""
        sz = round_size(sz, sz_decimals)
        legs = []
        for tpsl, px in (("sl", stop), ("tp", target)):
            legs.append({
                "coin": coin,
                "is_buy": not was_buy,           # opposite side to close
                "sz": sz,
                "limit_px": round_px(px),
                "order_type": {"trigger": {"triggerPx": round_px(px),
                                           "isMarket": True,
                                           "tpsl": tpsl}},
                "reduce_only": True,
                "cloid": None,
            })
        r = self.ex.bulk_orders(legs, grouping="positionTpsl")
        if r.get("status") != "ok":
            raise HLError(f"TP/SL rejected: {r}")
        return r

    def close_market(self, coin: str, side: str, contracts: float) -> None:
        """Manual close (the bot normally lets the exchange fire the triggers)."""
        self.ex.market_close(coin, sz=round_size(contracts, self.instrument(coin)["szDecimals"]))
        self.cancel_open(coin)

    def cancel_open(self, coin: str) -> None:
        try:
            for o in self.info.open_orders(self.account):
                if o.get("coin") == coin:
                    self.ex.cancel(coin, int(o["oid"]))
        except Exception:  # noqa: BLE001
            pass


# --------------------------------------------------------------------------- #
def from_env(testnet: bool = True) -> HLClient:
    key = os.environ.get("HL_PRIVATE_KEY", "").strip()
    if not key:
        raise HLError(
            "HL_PRIVATE_KEY is not set.\n"
            "  testnet: generate a throwaway wallet, no account needed.\n"
            "           python src/hl_demo.py --new-wallet\n"
            "  then fund it from the faucet at app.hyperliquid-testnet.xyz"
        )
    if not testnet and os.environ.get("HL_ALLOW_MAINNET", "").lower() not in ("yes", "1", "true"):
        raise HLError("mainnet blocked: set HL_ALLOW_MAINNET=yes once you are sure")
    return HLClient(key, os.environ.get("HL_ACCOUNT_ADDRESS") or None, testnet=testnet)


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Hyperliquid adapter utilities")
    ap.add_argument("--new-wallet", action="store_true", help="generate a fresh testnet wallet")
    ap.add_argument("--meta", metavar="COIN", help="show instrument spec")
    ap.add_argument("--price", metavar="COIN", help="last price")
    ap.add_argument("--testnet", action="store_true", default=True)
    a = ap.parse_args()

    if a.new_wallet:
        from eth_account import Account
        acct = Account.create()
        print(f"address     {acct.address}")
        print(f"private key {acct.key.hex()}")
        print("\nSet it:   export HL_PRIVATE_KEY=\"%s\"" % acct.key.hex())
        print("Fund it:  https://app.hyperliquid-testnet.xyz/drip  (free fake USDC)")
    elif a.meta:
        f = HLFeed(a.meta, testnet=a.testnet)
        px = f.last_price()
        print(f"{a.meta}  last ${px:,.2f}")
        print(f"1h candles: {len(f.candles(300))} bars available")
    elif a.price:
        print(HLFeed(a.price, testnet=a.testnet).last_price())
    else:
        ap.print_help()
