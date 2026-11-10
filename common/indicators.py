"""Trailing indicators, in pandas, shared by the streaming job and the batch backfill.

Lifted out of spark/stream_bars.py so a caller can compute them without importing pyspark:
the Spark module pins JAVA_HOME and loads a JVM at import time, which is a steep price for
a FastAPI worker that only wants a moving average.

The streaming job and the backfill must agree exactly — a symbol backfilled today and the
same symbol streamed tomorrow have to produce the same numbers, or the join between them
is meaningless.
"""
import numpy as np
import pandas as pd

SMA_SHORT = 5
SMA_LONG = 20
ZSCORE_WINDOW = 20
ZSCORE_MIN_PERIODS = 5
# Enough prior bars to fill the longest rolling window on the first new row.
LOOKBACK = max(SMA_LONG, ZSCORE_WINDOW)

UPSERT = """
INSERT INTO price_bars (symbol, ts, window_minutes, open, high, low, close, volume,
                        sma_5, sma_20, vol_zscore, produced_at_ms, processed_at)
VALUES %s
ON CONFLICT (symbol, window_minutes, ts) DO UPDATE SET
    open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low,
    close = EXCLUDED.close, volume = EXCLUDED.volume,
    sma_5 = EXCLUDED.sma_5, sma_20 = EXCLUDED.sma_20,
    vol_zscore = EXCLUDED.vol_zscore,
    produced_at_ms = EXCLUDED.produced_at_ms, processed_at = EXCLUDED.processed_at
"""

# open/high/low are here for the anomaly features (gap and range); the indicators
# themselves only need close and volume.
#
# `ts < %s` anchors the lead-in to the batch's own earliest event time instead of simply
# taking the newest rows in the table. Those are the same thing while the stream only ever
# moves forward, but not when a day already in the table is reprocessed: the newest rows
# are then from the END of that day, so the batch gets no real lead-in and its first
# trailing windows are computed from too few bars. Anchoring on event time keeps a replay
# byte-for-byte identical to the original run.
HISTORY = """
SELECT symbol, ts, open, high, low, close, volume FROM (
    SELECT symbol, ts, open, high, low, close, volume,
           row_number() OVER (PARTITION BY symbol ORDER BY ts DESC) AS rn
    FROM price_bars
    WHERE window_minutes = %s AND symbol IN %s AND ts < %s
) t WHERE rn <= %s
"""


def _read_history(cur, symbols: tuple, window_minutes: int, before: pd.Timestamp,
                  lookback: int = LOOKBACK) -> pd.DataFrame:
    """The `lookback` bars per symbol immediately before `before`, as rolling-window lead-in.

    The indicators need LOOKBACK bars, but the direction model needs its whole sequence
    plus that model's own warm-up, so the deepest consumer sets the depth. Reading once at
    the widest depth beats two queries for overlapping ranges.
    """
    cur.execute(HISTORY, (window_minutes, symbols, before.to_pydatetime(), lookback))
    hist = pd.DataFrame(
        cur.fetchall(),
        columns=["symbol", "ts", "open", "high", "low", "close", "volume"])
    if not hist.empty:
        hist["ts"] = pd.to_datetime(hist["ts"], utc=True)
    return hist


def _with_indicators(new: pd.DataFrame, hist: pd.DataFrame) -> pd.DataFrame:
    """Attach sma_5, sma_20 and vol_zscore to `new`, using `hist` only as lead-in."""
    cols = ["symbol", "ts", "close", "volume"]
    combined = (
        pd.concat([hist[cols] if not hist.empty else hist, new[cols]], ignore_index=True)
        .drop_duplicates(subset=["symbol", "ts"], keep="last")
        .sort_values(["symbol", "ts"])
    )
    # An empty history frame arrives all-object, which would make `ts` an object column
    # and break the merge back onto `new`. Pin the dtype before anything depends on it.
    combined["ts"] = pd.to_datetime(combined["ts"], utc=True)
    combined["close"] = pd.to_numeric(combined["close"], errors="coerce")
    combined["volume"] = pd.to_numeric(combined["volume"], errors="coerce")
    grouped = combined.groupby("symbol", sort=False)
    combined["sma_5"] = grouped["close"].transform(
        lambda s: s.rolling(SMA_SHORT, min_periods=1).mean())
    combined["sma_20"] = grouped["close"].transform(
        lambda s: s.rolling(SMA_LONG, min_periods=1).mean())

    def zscore(s: pd.Series) -> pd.Series:
        mean = s.rolling(ZSCORE_WINDOW, min_periods=ZSCORE_MIN_PERIODS).mean()
        std = s.rolling(ZSCORE_WINDOW, min_periods=ZSCORE_MIN_PERIODS).std()
        # A flat volume window gives std 0; leave the score undefined rather than +/-inf.
        return (s - mean) / std.replace(0, np.nan)

    combined["vol_zscore"] = grouped["volume"].transform(zscore)

    indicators = combined[["symbol", "ts", "sma_5", "sma_20", "vol_zscore"]]
    return new.merge(indicators, on=["symbol", "ts"], how="left")




def null_safe(value):
    """NaN -> None so psycopg2 writes SQL NULL instead of the string 'NaN'."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    return value
