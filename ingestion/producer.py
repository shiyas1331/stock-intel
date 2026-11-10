"""Publish OHLCV bars to Kafka topic `ticks`.

Replay mode re-streams saved history (works any time of day, reproducible demos):
    python -m ingestion.producer --mode replay --speed 60            # 1 market minute per second
    python -m ingestion.producer --mode replay --date 2026-10-16 --speed 10
    python -m ingestion.producer --mode replay --speed 0 --dry-run   # as fast as possible, print only

Live mode polls yfinance for new 1-minute bars during NSE hours:
    python -m ingestion.producer --mode live --poll-seconds 60

Message: {symbol, ts (bar start, UTC ISO), open, high, low, close, volume, source, produced_at_ms}
Event timestamps are the original market times in both modes, so Spark windows stay correct
at any replay speed. produced_at_ms is wall-clock time, used for latency measurement.
"""
import argparse
import signal
import sys
import time

import pandas as pd

from common.config import HISTORY_DIR, KAFKA_BOOTSTRAP, TICKS_TOPIC
from common.symbols import load_symbols, seed_from_yaml
from common.kafka_io import JsonProducer
from common.marketdata import IST, bar_to_message, market_open, normalise_bars

MAX_GAP_SECONDS = 300  # cap overnight/weekend gaps during replay to 5 market minutes
_running = True


def _stop(*_):
    global _running
    _running = False


def load_history(interval: str, symbols: list[str], date: str | None) -> pd.DataFrame:
    frames = []
    for sym in symbols:
        path = HISTORY_DIR / interval / f"{sym}.parquet"
        if path.exists():
            frames.append(pd.read_parquet(path))
        else:
            print(f"warning: no history for {sym} at {path}")
    if not frames:
        sys.exit("No history found. Run: python -m ingestion.download_history")
    df = pd.concat(frames)
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    if date:
        df = df[df["ts"].dt.tz_convert(IST).dt.strftime("%Y-%m-%d") == date]
        if df.empty:
            sys.exit(f"No bars on {date}. Check available dates in the Parquet files.")
    return df.sort_values(["ts", "symbol"]).reset_index(drop=True)


def replay(producer: JsonProducer, df: pd.DataFrame, speed: float, loop: bool,
           max_messages: int | None, interval_minutes: int = 1):
    print(f"Replaying {len(df)} bars, {df.ts.min()} -> {df.ts.max()}, speed={f'{speed}x' if speed else 'max'}")
    while _running:
        prev_ts = None
        for ts, group in df.groupby("ts", sort=True):
            if not _running:
                break
            if prev_ts is not None and speed > 0:
                gap = min((ts - prev_ts).total_seconds(), MAX_GAP_SECONDS)
                time.sleep(gap / speed)
            for row in group.itertuples(index=False):
                producer.send(TICKS_TOPIC, row.symbol, bar_to_message(row, "replay", interval_minutes))
                if max_messages and producer.sent >= max_messages:
                    return
            prev_ts = ts
            if producer.sent % 500 < len(group):
                print(f"  sent={producer.sent} at market time {ts.tz_convert(IST):%Y-%m-%d %H:%M}")
        if not loop:
            break


def live(producer: JsonProducer, stocks: list[dict], poll_seconds: int, ignore_hours: bool, interval_minutes: int = 1):
    import yfinance as yf

    tickers = [s["yahoo"] for s in stocks]
    last_seen: dict[str, pd.Timestamp] = {}
    print(f"Live polling {len(tickers)} tickers every {poll_seconds}s")
    while _running:
        if not ignore_hours and not market_open():
            print("Market closed; sleeping 60s (use --ignore-hours to override)")
            time.sleep(60)
            continue
        started = time.time()
        try:
            raw = yf.download(tickers, period="1d", interval="1m", group_by="ticker",
                              auto_adjust=False, progress=False, threads=True)
        except Exception as exc:  # network hiccups shouldn't kill the producer
            print(f"yfinance error: {exc}")
            raw = None
        new_total = 0
        if raw is not None and not raw.empty:
            for s in stocks:
                try:
                    df = normalise_bars(raw[s["yahoo"]].copy(), s["symbol"])
                except KeyError:
                    continue
                df = df.iloc[:-1]  # last bar is still forming
                cutoff = last_seen.get(s["symbol"])
                if cutoff is not None:
                    df = df[df.ts > cutoff]
                for row in df.itertuples(index=False):
                    producer.send(TICKS_TOPIC, row.symbol, bar_to_message(row, "yfinance", interval_minutes))
                    new_total += 1
                if len(df):
                    last_seen[s["symbol"]] = df.ts.max()
        producer.flush()
        print(f"  poll done: {new_total} new bars, total sent={producer.sent}")
        time.sleep(max(0, poll_seconds - (time.time() - started)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["replay", "live"], default="replay")
    ap.add_argument("--interval", choices=["1m", "5m"], default="1m", help="replay: which history to stream")
    ap.add_argument("--speed", type=float, default=60, help="replay: market-time multiplier, 0 = no delay")
    ap.add_argument("--date", help="replay: only this IST trading day, YYYY-MM-DD")
    ap.add_argument("--loop", action="store_true", help="replay: start over when finished")
    ap.add_argument("--symbols", nargs="+", help="subset of watchlist symbols")
    ap.add_argument("--poll-seconds", type=int, default=60, help="live: poll interval")
    ap.add_argument("--ignore-hours", action="store_true", help="live: poll even when market is closed")
    ap.add_argument("--max-messages", type=int, help="stop after N messages (testing)")
    ap.add_argument("--dry-run", action="store_true", help="print messages instead of sending to Kafka")
    args = ap.parse_args()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    seed_from_yaml()
    # ready_only: a symbol added through the API has no Parquet file until its download
    # finishes, and replaying it would only print "no history" on every pass.
    stocks = load_symbols(ready_only=True)
    if args.symbols:
        wanted = {s.upper() for s in args.symbols}
        stocks = [s for s in stocks if s["symbol"] in wanted]

    # Stamped onto every message so a Spark job can tell 1-minute bars from 5-minute ones
    # on a shared topic. Live polling only ever produces 1-minute bars.
    interval_minutes = int(args.interval.rstrip("m")) if args.mode == "replay" else 1

    producer = JsonProducer(KAFKA_BOOTSTRAP, dry_run=args.dry_run)
    try:
        if args.mode == "replay":
            df = load_history(args.interval, [s["symbol"] for s in stocks], args.date)
            replay(producer, df, args.speed, args.loop, args.max_messages,
                   interval_minutes)
        else:
            live(producer, stocks, args.poll_seconds, args.ignore_hours,
                 interval_minutes)
    finally:
        producer.flush()
        print(f"Done. sent={producer.sent} failed={producer.failed}")


if __name__ == "__main__":
    main()
