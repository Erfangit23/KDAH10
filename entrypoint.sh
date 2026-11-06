#!/bin/sh
# Assembles the bot command from environment variables so the same image runs
# paper, OKX demo, or Hyperliquid testnet without editing the Dockerfile.
set -e

SYMBOL="${SYMBOL:-BTCUSDT}"
EQUITY="${EQUITY:-1000}"
RISK="${RISK:-0.02}"
EXCHANGE="${EXCHANGE:-okx}"
MODE="${MODE:-paper}"

# Railway mounts the volume at /data. Without one these are ephemeral.
: "${K10_STATE_DIR:=/data/state}"
: "${K10_LOG_DIR:=/data/logs}"
export K10_STATE_DIR K10_LOG_DIR
mkdir -p "$K10_STATE_DIR" "$K10_LOG_DIR"

# capture before set -- rewrites the positional parameters
PRINT_ONLY="${K10_PRINT_ONLY:-}"
if [ "${1:-}" = "--print" ]; then
    PRINT_ONLY=1
fi

set -- --symbol "$SYMBOL" --equity "$EQUITY" --risk "$RISK" --exchange "$EXCHANGE"
if [ "$MODE" = "demo" ]; then
    set -- "$@" --demo
fi
if [ "${RESET:-}" = "yes" ]; then
    set -- "$@" --reset
fi

if [ "$PRINT_ONLY" = "1" ]; then
    echo "python src/bot.py $*"
    exit 0
fi

echo "──────────────────────────────────────────────"
echo " K10 starting"
echo " symbol    $SYMBOL"
echo " equity    \$$EQUITY (simulated)"
echo " risk      $RISK per trade"
echo " venue     $EXCHANGE / $MODE"
echo " state     $K10_STATE_DIR"
echo " logs      $K10_LOG_DIR"
if [ -n "${TG_BOT_TOKEN:-}" ] && [ -n "${TG_CHAT_ID:-}" ]; then
    echo " telegram  enabled (chat $TG_CHAT_ID)"
else
    echo " telegram  OFF — set TG_BOT_TOKEN and TG_CHAT_ID"
fi
echo "──────────────────────────────────────────────"

exec python src/bot.py "$@"
