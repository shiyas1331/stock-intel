import time
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

import pandas as pd

IST = ZoneInfo("Asia/Kolkata")
FIELDS = ["open", "high", "low", "close", "volume"]


def normalise_bars(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    """yfinance frame for one ticker -> columns [ts(UTC), symbol, open, high, low, close, volume]."""
    if df is None or df.empty:
        return pd.DataFrame(columns=["ts", "symbol", *FIELDS])
    df = df.rename(columns=lambda c: str(c).lower())
    df = df[[c for c in FIELDS if c in df.columns]].dropna(subset=["close"])
    idx = pd.to_datetime(df.index)
    idx = idx.tz_localize(IST) if idx.tz is None else idx
    df.index = idx.tz_convert("UTC")
    df.index.name = "ts"
    df["volume"] = df["volume"].fillna(0).astype("int64")
    df["symbol"] = symbol
    return df.reset_index()[["ts", "symbol", *FIELDS]]


def bar_to_message(row, source: str, interval_minutes: int = 1) -> dict:
    """One bar as a Kafka message.

    `interval_minutes` says how wide the bar is. Without it the topic carried 1-minute and
    5-minute bars that looked identical, and a Spark job could not tell which was which —
    it would aggregate whichever it happened to read into its own window width. Consumers
    now filter on this field.
    """
    return {
        "interval_minutes": interval_minutes,
        "symbol": row.symbol,
        "ts": pd.Timestamp(row.ts).isoformat(),
        "open": float(row.open),
        "high": float(row.high),
        "low": float(row.low),
        "close": float(row.close),
        "volume": int(row.volume),
        "source": source,
        "produced_at_ms": int(time.time() * 1000),
    }


def market_open(now: datetime | None = None) -> bool:
    now = (now or datetime.now(IST)).astimezone(IST)
    return now.weekday() < 5 and dtime(9, 15) <= now.time() <= dtime(15, 31)
