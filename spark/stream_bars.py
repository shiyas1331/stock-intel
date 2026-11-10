"""Spark Structured Streaming: Kafka `ticks` -> windowed OHLCV + indicators -> Postgres.

Writes `price_bars`, and scores each micro-batch with the Isolation Forest into `alerts`
(Day 6) and the direction model into `forecasts` (Day 8). Both run in their own
transaction after the bars are committed, so a model problem can never cost us the bars,
which are the primary product. Each model also checks that its bar width matches the
job's, since a 1-minute model asked to read 5-minute bars fails silently rather than
loudly.

    python -m spark.stream_bars                          # 1-minute windows, from latest
    python -m spark.stream_bars --from-beginning         # replay the whole topic
    python -m spark.stream_bars --window-minutes 5       # 5-minute bars
    python -m spark.stream_bars --no-alerts              # skip anomaly scoring
    python -m spark.stream_bars --no-forecasts           # skip direction forecasts

Event-time tumbling windows aggregate incoming bars into OHLCV. Because `ts` carries the
original market time, windows stay correct no matter how fast the producer replays.

SMA and the volume z-score are trailing indicators, so they cannot come from a single
window. Each micro-batch therefore reads the preceding bars back from Postgres, computes
the indicators in pandas, and upserts. The upsert makes the whole job idempotent: replaying
the same offsets rewrites identical rows instead of duplicating them.
"""
import argparse
import sys

import numpy as np
import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

from common.config import KAFKA_BOOTSTRAP, PG_DSN, TICKS_TOPIC
from common.sparkenv import configure
from ml.score_anomaly import DEFAULT_COOLDOWN_MINUTES, DEFAULT_MODEL, AnomalyScorer
from ml.score_forecast import DEFAULT_MODEL as FORECAST_MODEL, ForecastScorer

configure()

import pyspark  # noqa: E402  (after configure(), which pins JAVA_HOME)
from pyspark.sql import SparkSession, functions as F  # noqa: E402
from pyspark.sql.types import (  # noqa: E402
    DoubleType, LongType, StringType, StructField, StructType,
)

# Mirrors the producer's message contract (see PROJECT.md).
TICK_SCHEMA = StructType([
    StructField("symbol", StringType()),
    StructField("ts", StringType()),
    StructField("open", DoubleType()),
    StructField("high", DoubleType()),
    StructField("low", DoubleType()),
    StructField("close", DoubleType()),
    StructField("volume", LongType()),
    StructField("source", StringType()),
    StructField("produced_at_ms", LongType()),
])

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


def _null(value):
    """NaN -> None so psycopg2 writes SQL NULL instead of the string 'NaN'."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    return value


def _rows_for_insert(enriched: pd.DataFrame, window_minutes: int) -> list[tuple]:
    now = pd.Timestamp.now(tz="UTC").to_pydatetime()
    rows = []
    for r in enriched.itertuples(index=False):
        produced = _null(r.produced_at_ms)
        volume = _null(r.volume)
        rows.append((
            r.symbol, r.ts.to_pydatetime(), window_minutes,
            _null(r.open), _null(r.high), _null(r.low), _null(r.close),
            int(volume) if volume is not None else None,
            _null(r.sma_5), _null(r.sma_20), _null(r.vol_zscore),
            int(produced) if produced is not None else None,
            now,
        ))
    return rows


def make_writer(window_minutes: int, scorer: AnomalyScorer | None,
                forecaster: ForecastScorer | None):
    """Build the foreachBatch callback. Runs on the driver, once per micro-batch."""

    def write_batch(batch_df, batch_id: int) -> None:
        new = batch_df.toPandas()
        if new.empty:
            return
        new["ts"] = pd.to_datetime(new["ts"], utc=True)
        symbols = tuple(new["symbol"].unique())

        lookback = max(LOOKBACK, forecaster.lookback if forecaster else 0)
        with psycopg2.connect(PG_DSN) as conn, conn.cursor() as cur:
            hist = _read_history(cur, symbols, window_minutes, new['ts'].min(), lookback)
            enriched = _with_indicators(new, hist)
            execute_values(cur, UPSERT, _rows_for_insert(enriched, window_minutes))
            conn.commit()

        # Separate transaction, and `hist` is reused from memory rather than re-read.
        alerts = 0
        if scorer is not None:
            try:
                with psycopg2.connect(PG_DSN) as conn, conn.cursor() as cur:
                    alerts = scorer.score(cur, new, hist)
                    conn.commit()
            except Exception as exc:  # noqa: BLE001 - never let scoring stop ingestion
                print(f"batch {batch_id}: anomaly scoring failed: {exc!r}", flush=True)

        forecasts = 0
        if forecaster is not None:
            try:
                with psycopg2.connect(PG_DSN) as conn, conn.cursor() as cur:
                    forecasts = forecaster.score(cur, new, hist)
                    conn.commit()
            except Exception as exc:  # noqa: BLE001 - same reasoning as above
                print(f"batch {batch_id}: forecasting failed: {exc!r}", flush=True)

        lag = ""
        if new["produced_at_ms"].notna().any():
            now_ms = pd.Timestamp.now(tz="UTC").timestamp() * 1000
            lag = f"  lag={int(now_ms - new['produced_at_ms'].max())}ms"
        alert_note = f", {alerts} alerts" if alerts else ""
        forecast_note = f", {forecasts} forecasts" if forecasts else ""
        print(f"batch {batch_id}: {len(new)} bars, {len(symbols)} symbols"
              f"{alert_note}{forecast_note}, "
              f"up to {new['ts'].max():%Y-%m-%d %H:%M}{lag}", flush=True)

    return write_batch


def build_session(window_minutes: int) -> SparkSession:
    kafka_pkg = f"org.apache.spark:spark-sql-kafka-0-10_2.12:{pyspark.__version__}"
    return (
        SparkSession.builder
        .appName(f"stock-intel-bars-{window_minutes}m")
        .master("local[*]")
        .config("spark.jars.packages", kafka_pkg)
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "4")  # local run; the default 200 is waste
        .config("spark.sql.streaming.schemaInference", "false")
        .getOrCreate()
    )


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--window-minutes", type=int, default=1)
    ap.add_argument("--trigger-seconds", type=int, default=10)
    ap.add_argument("--watermark-minutes", type=int, default=2,
                    help="how late a bar may arrive and still be counted")
    ap.add_argument("--from-beginning", action="store_true",
                    help="read the topic from offset 0 instead of only new messages")
    ap.add_argument("--max-offsets-per-trigger", type=int, default=5000,
                    help="cap messages per micro-batch so a backlog is drained in steps")
    ap.add_argument("--no-alerts", action="store_true",
                    help="skip Isolation Forest scoring; write bars only")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--no-forecasts", action="store_true",
                    help="skip direction forecasts; write bars (and alerts) only")
    ap.add_argument("--forecast-model", default=FORECAST_MODEL)
    ap.add_argument("--cooldown-minutes", type=int, default=DEFAULT_COOLDOWN_MINUTES,
                    help="suppress repeat alerts per symbol unless severity rises")
    ap.add_argument("--checkpoint", default=None,
                    help="checkpoint dir (default: checkpoints/price_bars_<window>m)")
    args = ap.parse_args()

    checkpoint = args.checkpoint or f"checkpoints/price_bars_{args.window_minutes}m"

    scorer = None
    if not args.no_alerts:
        scorer = AnomalyScorer(args.model, args.cooldown_minutes)
        if scorer.window_minutes != args.window_minutes:
            sys.exit(
                f"{args.model} was fitted on {scorer.window_minutes}m bars but this job "
                f"runs {args.window_minutes}m windows. Retrain with "
                f"`python -m ml.train_anomaly --window-minutes {args.window_minutes}`."
            )
        print(f"Anomaly model {args.model} (trained {scorer.trained_at}), "
              f"{args.cooldown_minutes}m cooldown.", flush=True)

    forecaster = None
    if not args.no_forecasts:
        forecaster = ForecastScorer(args.forecast_model)
        if forecaster.window_minutes != args.window_minutes:
            sys.exit(
                f"{args.forecast_model} was trained on {forecaster.window_minutes}m bars "
                f"but this job runs {args.window_minutes}m windows. Retrain with "
                f"`python -m ml.train_lstm --interval {args.window_minutes}m`, or pass "
                f"--no-forecasts."
            )
        print(f"Forecast model {args.forecast_model} ({forecaster.version}), "
              f"{forecaster.horizon_min}min horizon, "
              f"measured accuracy {forecaster.accuracy}%.", flush=True)

    spark = build_session(args.window_minutes)
    spark.sparkContext.setLogLevel("WARN")

    raw = (
        spark.readStream.format("kafka")
        .option("kafka.bootstrap.servers", KAFKA_BOOTSTRAP)
        .option("subscribe", TICKS_TOPIC)
        .option("startingOffsets", "earliest" if args.from_beginning else "latest")
        # Without this a backlog arrives as one enormous batch, which blows up the
        # driver's pandas step and makes the latency figure meaningless.
        .option("maxOffsetsPerTrigger", str(args.max_offsets_per_trigger))
        .option("failOnDataLoss", "false")
        .load()
    )

    parsed = (
        raw.select(F.from_json(F.col("value").cast("string"), TICK_SCHEMA).alias("m"))
        .select("m.*")
        .withColumn("ts", F.to_timestamp("ts"))
        .filter(F.col("symbol").isNotNull() & F.col("ts").isNotNull())
    )

    # min_by/max_by pick open and close by event time; plain first()/last() would be
    # non-deterministic because rows arrive in no guaranteed order within a window.
    windowed = (
        parsed
        .withWatermark("ts", f"{args.watermark_minutes} minutes")
        .groupBy(F.col("symbol"), F.window(F.col("ts"), f"{args.window_minutes} minutes"))
        .agg(
            F.expr("min_by(open, ts)").alias("open"),
            F.max("high").alias("high"),
            F.min("low").alias("low"),
            F.expr("max_by(close, ts)").alias("close"),
            F.sum("volume").alias("volume"),
            F.max("produced_at_ms").alias("produced_at_ms"),
        )
        .select("symbol", F.col("window.start").alias("ts"), "open", "high", "low",
                "close", "volume", "produced_at_ms")
    )

    query = (
        windowed.writeStream
        .outputMode("append")  # emit a window once the watermark closes it
        .foreachBatch(make_writer(args.window_minutes, scorer, forecaster))
        .option("checkpointLocation", checkpoint)
        .trigger(processingTime=f"{args.trigger_seconds} seconds")
        .start()
    )

    print(f"Streaming {TICKS_TOPIC} -> price_bars"
          f"{'' if scorer is None else ' + alerts'}"
          f"{'' if forecaster is None else ' + forecasts'} "
          f"({args.window_minutes}m windows, checkpoint {checkpoint}). Ctrl-C to stop.",
          flush=True)
    try:
        query.awaitTermination()
    except KeyboardInterrupt:
        print("\nstopping...", flush=True)
        query.stop()
        spark.stop()
        sys.exit(0)


if __name__ == "__main__":
    main()
