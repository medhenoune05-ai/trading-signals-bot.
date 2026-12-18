import os
import time
import logging
import requests
import pandas as pd
from telegram import Bot
from telegram.error import TelegramError

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "").strip()
CHAT_ID = os.getenv("CHAT_ID", "").strip()
TWELVEDATA_API_KEY = os.getenv("TWELVEDATA_API_KEY", "").strip()
SYMBOL = os.getenv("SYMBOL", "EUR/USD").strip()
INTERVAL = os.getenv("INTERVAL", "1min").strip()
CHECK_SECONDS = int(os.getenv("CHECK_SECONDS", "60"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)
log = logging.getLogger("PocketSignals")

def get_candles():
    if not TWELVEDATA_API_KEY:
        raise RuntimeError("Missing TWELVEDATA_API_KEY")
    response = requests.get(
        "https://api.twelvedata.com/time_series",
        params={
            "symbol": SYMBOL,
            "interval": INTERVAL,
            "outputsize": 80,
            "apikey": TWELVEDATA_API_KEY,
            "format": "JSON",
        },
        timeout=20,
    )
    response.raise_for_status()
    data = response.json()
    if "values" not in data:
        raise RuntimeError(data.get("message", str(data)))
    df = pd.DataFrame(data["values"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df.dropna(subset=["close"]).sort_values("datetime")
    if len(df) < 30:
        raise RuntimeError("Not enough candle data")
    return df

def calculate_signal(df):
    close = df["close"]
    ma9 = close.rolling(9).mean()
    ma21 = close.rolling(21).mean()

    delta = close.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, float("nan"))
    rsi = 100 - (100 / (1 + rs))

    last = len(df) - 1
    prev = last - 1
    if pd.isna(rsi.iloc[last]) or pd.isna(ma21.iloc[last]):
        return None, "المعطيات غير كافية"

    # Conservative confirmation: MA crossover direction + RSI filter.
    if ma9.iloc[prev] <= ma21.iloc[prev] and ma9.iloc[last] > ma21.iloc[last] and 50 < rsi.iloc[last] < 70:
        return "BUY", f"MA9 تجاوز MA21 صعوداً و RSI={rsi.iloc[last]:.1f}"
    if ma9.iloc[prev] >= ma21.iloc[prev] and ma9.iloc[last] < ma21.iloc[last] and 30 < rsi.iloc[last] < 50:
        return "SELL", f"MA9 تجاوز MA21 هبوطاً و RSI={rsi.iloc[last]:.1f}"
    return None, f"لا توجد إشارة مؤكدة حالياً (RSI={rsi.iloc[last]:.1f})"

def main():
    if not TELEGRAM_TOKEN or not CHAT_ID:
        raise RuntimeError("Set TELEGRAM_TOKEN and CHAT_ID environment variables")
    bot = Bot(token=TELEGRAM_TOKEN)
    last_candle = None
    log.info("Starting signals-only bot for %s (%s)", SYMBOL, INTERVAL)

    while True:
        try:
            df = get_candles()
            candle_time = str(df.iloc[-1]["datetime"])
            if candle_time != last_candle:
                last_candle = candle_time
                signal, reason = calculate_signal(df)
                if signal:
                    message = (
                        f"🔔 PocketSignals Mauritania\n"
                        f"الأصل: {SYMBOL}\n"
                        f"الإطار: {INTERVAL}\n"
                        f"الإشارة: {'🟢 BUY شراء' if signal == 'BUY' else '🔴 SELL بيع'}\n"
                        f"السبب: {reason}\n\n"
                        "⚠️ إشارة تعليمية وليست ضماناً للربح. تحقق من السعر على Pocket Option قبل أي قرار."
                    )
                    bot.send_message(chat_id=CHAT_ID, text=message)
                    log.info("Sent %s for candle %s", signal, candle_time)
                else:
                    log.info("%s", reason)
        except (requests.RequestException, TelegramError, RuntimeError, ValueError) as exc:
            log.exception("Cycle failed: %s", exc)
        time.sleep(CHECK_SECONDS)

if __name__ == "__main__":
    main()
