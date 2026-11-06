# Running K10 with no KYC — Hyperliquid

Every centralised exchange now requires identity verification before it issues  
trade-enabled API keys. That is true of OKX, Bybit, Binance, Bitget and KuCoin,  
and it is not negotiable. Hyperliquid is a perpetual-futures DEX: authentication  
is a wallet signature, so there is **no account, no signup and no KYC** at any  
stage — testnet or mainnet.

`src/hl_demo.py` is a drop-in replacement for `okx_demo.py`. Same method names,  
so `DemoBroker` in `bot.py` works unchanged.

---

## What was measured on 2026-11-06

|                                  | Hyperliquid                 | OKX (what we tested) |
| -------------------------------- | --------------------------- | -------------------- |
| BTC perp mark                    | $76,203                     | —                    |
| 24h BTC volume                   | **$5.02 B**                 | —                    |
| Open interest                    | 41,527 BTC                  | —                    |
| Taker fee                        | **0.045%** → 9bp round trip | 0.05% → 10bp         |
| Round-trip cost used in backtest | —                           | 12bp                 |
| Size step                        | **0.00001 BTC** ($0.76)     | 0.0001 BTC           |
| Min order                        | $10 notional (0.00014 BTC)  | ~$10                 |
| Max leverage                     | 40×                         | 20×                  |
| Funding interval                 | **hourly**                  | every 8h             |
| Funding now                      | 0.0000125/h → 10.95%/yr     | ~6–8%/yr             |
| KYC                              | **none**                    | required for live    |

Two of those matter for the edge:

- **9bp round trip is cheaper than the 12bp the backtest assumed.** The strategy  
  has more margin here than it did in the simulation, not less.
- **Funding is hourly instead of 8-hourly.** A 22-hour hold pays ~22 times instead  
  of ~3. At today's rate that is 0.0275% per trade gross — the same order of  
  magnitude as the 0.024% net drag measured on OKX, so the earlier funding  
  estimate still holds.

---

## Setup — 4 steps, no identity

### 1. Generate a wallet

```bash
python src/hl_demo.py --new-wallet
```

```
address     0x20aEa73f411427f625a679AaFf5E19085a785Dc2
private key b3846a79f9ac752447f5e463c4b2241e603205e1f86ac7a850b31f6e868c0923
```

This is a real Ethereum keypair generated offline on your machine. Nobody issues  
it, nobody can freeze it, and losing it means losing the funds. Save it somewhere  
that is not this repo.

### 2. Fund it with fake money (testnet)

Open `app.hyperliquid-testnet.xyz/drip`, paste the address, request USDC. Free,  
instant, no verification.

### 3. Set the key

```bash
export HL_PRIVATE_KEY="b3846a79..."
# optional: only if you later use an approved API wallet instead of the main one
# export HL_ACCOUNT_ADDRESS="0x...main-wallet..."
```

### 4. Verify, then run

```bash
python src/bot.py --exchange hl --check --equity 1000 --risk 0.02
python src/bot.py --exchange hl --equity 1000 --risk 0.02 --demo --reset
```

Paper mode (no keys, live prices, fake fills) works without any of steps 1–3:

```bash
python src/bot.py --exchange hl --equity 1000 --risk 0.02
```

---

## What is different from the OKX adapter

**Auth is a signature, not a secret.** There is no API key to leak. The private  
key signs each order locally with EIP-712; it never travels over the wire. The  
tradeoff is that the key file *is* the account — treat it like cash.

**Use an API wallet for anything long-running.** Approve a separate key from your  
main wallet (`approve_agent`), set `HL_PRIVATE_KEY` to the agent key and  
`HL_ACCOUNT_ADDRESS` to the main wallet. Then a leaked agent key can trade but  
cannot withdraw. The code supports this already.

**TP/SL are separate trigger orders, not attached to the entry.** Hyperliquid  
has no "attached algo order" field. The adapter submits them as a  
`positionTpsl` group immediately after the fill. If that group is rejected, the  
adapter **market-closes the position and raises** rather than leaving it naked —  
**a naked position with no stop is worse than a missed trade.**

**Everything is public.** Your address, positions, entries and PnL are on-chain  
and readable by anyone. For a breakout system that means the edge is copyable.  
Minor, but you should know it.

**No fiat ramp.** You cannot deposit a card. Funding means moving USDC onto  
Hyperliquid's bridge from Arbitrum. That is the real friction, not KYC.

---

## Before you switch

Testnet liquidity is thin and its order book is not the mainnet book. Use testnet  
to prove the **plumbing** — orders fire, stops sit on the exchange, state  
survives a restart. Do not use it to estimate slippage. Slippage has to be  
measured on mainnet with small size, and that is the last step, not the first.

The 30-trade validation still applies. `python src/bot.py --report` prints  
realised expectancy against the +0.301R benchmark regardless of venue.
