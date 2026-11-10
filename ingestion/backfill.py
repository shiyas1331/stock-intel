"""Write a symbol's saved history straight into `price_bars`.

    python -m ingestion.backfill TATAPOWER

Backfill is a **batch** operation, deliberately not routed through Kafka and Spark.

The streaming job carries a watermark: once it has seen bars from 9 November it discards
anything older as late data, which is correct for a live stream and fatal for a backfill,
since a newly added symbol's history is weeks old by definition. Publishing that history
to the topic looked like it worked — the messages were accepted — and then silently
produced nothing. A batch upsert has no watermark to fall foul of.

Indicators come from common/indicators.py, the same code the streaming job runs, so a
symbol backfilled today and streamed tomorrow produce the same numbers.
"""
import argparse

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

from common.config import HISTORY_DIR, PG_DSN
from common.indicators import _with_indicators, null_safe

UPSERT = """
INSERT INTO price_bars (symbol, ts, window_minutes, open, high, low, close, volume,
                        sma_5, sma_20, vol_zscore, processed_at)
VALUES %s
ON CONFLICT (symbol, window_minutes, ts) DO UPDATE SET
    open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low,
    close = EXCLUDED.close, volume = EXCLUDED.volume,
    sma_5 = EXCLUDED.sma_5, sma_20 = EXCLUDED.sma_20,
    vol_zscore = EXCLUDED.vol_zscore, processed_at = EXCLUDED.processed_at
"""


def backfill(symbol: str, interval: str = "1m", dsn: str = PG_DSN) -> int:
    """Load the Parquet history, compute indicators, upsert. Returns rows written."""
    path = HISTORY_DIR / interval / f"{symbol}.parquet"
    if not path.exists():
        raise FileNotFoundError(f"no {interval} history for {symbol} at {path}")

    bars = pd.read_parquet(path)
    bars["ts"] = pd.to_datetime(bars["ts"], utc=True)
    bars = bars.sort_values("ts")
    if bars.empty:
        return 0

    window_minutes = int(interval.rstrip("m"))
    # The whole file at once, so every rolling window has its real lead-in rather than
    # restarting partway through and producing a different SMA than the stream would.
    enriched = _with_indicators(bars, bars.iloc[:0])

    now = pd.Timestamp.now(tz="UTC").to_pydatetime()
    rows = []
    for r in enriched.itertuples(index=False):
        volume = null_safe(r.volume)
        rows.append((
            r.symbol, r.ts.to_pydatetime(), window_minutes,
            null_safe(r.open), null_safe(r.high), null_safe(r.low), null_safe(r.close),
            int(volume) if volume is not None else None,
            null_safe(r.sma_5), null_safe(r.sma_20), null_safe(r.vol_zscore), now,
        ))

    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        execute_values(cur, UPSERT, rows)
        conn.commit()
    return len(rows)


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("symbols", nargs="*", help="symbols to backfill; omit with --all")
    ap.add_argument("--all", action="store_true",
                    help="every enabled symbol in the watchlist")
    ap.add_argument("--interval", default="1m", choices=["1m", "5m", "both"])
    args = ap.parse_args()

    if args.all:
        from common.symbols import load_symbols
        wanted = [s["symbol"] for s in load_symbols()]
    elif args.symbols:
        wanted = [s.upper() for s in args.symbols]
    else:
        ap.error("name at least one symbol, or pass --all")

    intervals = ["1m", "5m"] if args.interval == "both" else [args.interval]
    total = 0
    for symbol in wanted:
        for interval in intervals:
            try:
                written = backfill(symbol, interval)
            except FileNotFoundError:
                # Normal when only one interval has been downloaded for a symbol.
                continue
            total += written
            print(f"  {symbol}: {written} {interval} bars")
    print(f"{total} bars written in total")


if __name__ == "__main__":
    main()
