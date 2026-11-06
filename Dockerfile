# K10 breakout bot — Railway image
#
# Two stages so a missing prebuilt wheel can still compile, without shipping a
# compiler in the runtime image.
FROM python:3.11-slim AS build

RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc g++ python3-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt


FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY --from=build /install /usr/local
COPY . .
RUN chmod +x entrypoint.sh

# Defaults; override any of these in Railway → Variables.
ENV SYMBOL=BTCUSDT \
    EQUITY=1000 \
    RISK=0.02 \
    EXCHANGE=okx \
    MODE=paper \
    K10_STATE_DIR=/data/state \
    K10_LOG_DIR=/data/logs

# Never runs --reset, so a redeploy cannot wipe an open position.
CMD ["./entrypoint.sh"]
