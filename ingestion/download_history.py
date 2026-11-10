"""Download historical bars for the watchlist and save one Parquet file per symbol.

Yahoo limits: 1m bars ~ last 7 days, 5m bars ~ last 60 days.
    python -m ingestion.download_history                # both 1m and 5m
    python -m ingestion.download_history --intervals 5m
"""
import argparse
import time

import pandas as pd
import yfinance as yf

from common.config import DATA_DIR, HISTORY_DIR
from common.symbols import load_symbols, seed_from_yaml
from common.marketdata import normalise_bars

PERIODS = {"1m": "7d", "5m": "60d"}
RETRIES = 3

# yfinance keeps a SQLite timezone cache; the default shared location gets
# "database is locked" errors when its download threads hit it at once.
_CACHE = DATA_DIR / "yf_cache"
_CACHE.mkdir(parents=True, exist_ok=True)
yf.set_tz_cache_location(str(_CACHE))


def _frame_for(raw, ticker: str):
    """Pull one ticker out of a group_by='ticker' download; None if absent/empty."""
    try:
        sub = raw[ticker].copy()
    except (KeyError, TypeError):
        return None
    return None if sub.dropna(how="all").empty else sub


def download(interval: str, stocks: list[dict]) -> None:
    out_dir = HISTORY_DIR / interval
    out_dir.mkdir(parents=True, exist_ok=True)
    tickers = [s["yahoo"] for s in stocks]
    print(f"Downloading {interval} bars ({PERIODS[interval]}) for {len(tickers)} tickers...")
    raw = yf.download(
        tickers, period=PERIODS[interval], interval=interval,
        group_by="ticker", auto_adjust=False, progress=False, threads=True,
    )
    for s in stocks:
        sub = _frame_for(raw, s["yahoo"])
        for attempt in range(RETRIES):  # yfinance threads occasionally drop a ticker
            if sub is not None:
                break
            time.sleep(1 + attempt)
            print(f"  {s['symbol']}: retrying ({attempt + 1}/{RETRIES})")
            single = yf.download(s["yahoo"], period=PERIODS[interval], interval=interval,
                                 group_by="ticker", auto_adjust=False, progress=False, threads=False)
            sub = _frame_for(single, s["yahoo"])
            if sub is None and single is not None and not single.empty:
                sub = single  # single-ticker download may come back without the ticker level
        if sub is None:
            print(f"  {s['symbol']}: no data returned after {RETRIES} retries")
            continue
        df = normalise_bars(sub, s["symbol"])
        path = out_dir / f"{s['symbol']}.parquet"
        if path.exists():  # merge with earlier downloads so history keeps growing
            df = (pd.concat([pd.read_parquet(path), df])
                    .drop_duplicates(subset=["ts"], keep="last")
                    .sort_values("ts"))
        df.to_parquet(path, index=False)
        if len(df):
            print(f"  {s['symbol']}: {len(df)} bars, {df.ts.min()} -> {df.ts.max()}")
        else:
            print(f"  {s['symbol']}: 0 bars")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--intervals", nargs="+", choices=list(PERIODS), default=list(PERIODS))
    args = ap.parse_args()
    seed_from_yaml()
    stocks = load_symbols()
    for interval in args.intervals:
        download(interval, stocks)


if __name__ == "__main__":
    main()
