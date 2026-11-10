"""Anomaly features, shared by training (Day 5) and Spark scoring (Day 6).

Both paths must build features identically or the model sees a different distribution
live than it was fitted on, so the feature code lives here and nowhere else.

Every feature is dimensionless (a ratio or a z-score), never a rupee amount. That is
deliberate: RELIANCE trades near 1,400 and MARUTI near 11,000, so absolute moves are not
comparable, while percentage moves are. It lets one model cover the whole watchlist
instead of fifteen per-symbol models fitted on a week of data each.

Every trailing window is computed *within a trading session*, and that is the point of
this module. NSE trades 09:15-15:30 IST, so consecutive bars straddle a 17.75-hour
overnight break. The price_bars columns sma_20 and vol_zscore are rolled straight across
that break by the Day 3 job, which is harmless for charting but wrong here: at 09:16 the
"20-bar average" still describes yesterday afternoon, and the overnight gap then reads as
a 2-3% deviation from trend. Fitted on those columns the model became a market-open
detector — the first scorable bar of a session was 0.3% of rows but 16.5% of HIGH alerts.
So the session-spanning columns are ignored and the equivalents are recomputed here per
session, from raw close and volume, which both callers already have.

The cost is a warm-up: the first bar of a session has no previous close and the next few
have too little history for a 20-bar window, so roughly the first five minutes after the
open are unscorable and never alert. That is the honest trade — a baseline built from
yesterday is not a baseline.
"""
import numpy as np
import pandas as pd

# Column order the model was fitted on. The pipeline is index-based once fitted, so this
# order is part of the artifact contract — append here, never reorder.
FEATURES = [
    "ret_1",       # close-to-close return, this bar
    "gap_pct",     # open vs previous close
    "range_pct",   # (high - low) / close
    "vol_zscore",  # volume vs its trailing in-session mean
    "sma_dev",     # close vs the trailing in-session average
    "ret_z",       # this bar's return against trailing return volatility
]

TRAIL_WINDOW = 20
TRAIL_MIN_PERIODS = 5

# Prior bars per symbol a caller should read back so the first new row has its windows
# filled. Bars that fall in an earlier session are still fetched and still help nothing —
# they are separated out by _session_index — so this is an upper bound, not a promise.
LOOKBACK = TRAIL_WINDOW

# Columns build_features needs from price_bars.
INPUT_COLUMNS = ["symbol", "ts", "open", "high", "low", "close", "volume"]

# Human-readable text for the `alerts.reason` column, keyed by feature.
_REASON = {
    "ret_1":      lambda v: f"price moved {v * 100:+.2f}% in one bar",
    "gap_pct":    lambda v: f"opened {v * 100:+.2f}% away from the previous close",
    "range_pct":  lambda v: f"bar range was {v * 100:.2f}% of price",
    "vol_zscore": lambda v: f"volume {v:+.1f}σ vs its in-session average",
    "sma_dev":    lambda v: f"trading {v * 100:+.2f}% from the in-session average",
    "ret_z":      lambda v: f"return was {v:+.1f}σ vs recent volatility",
}


def session_index(df: pd.DataFrame, window_minutes: int) -> pd.Series:
    """Number each symbol's trading sessions, by finding the gaps between bars.

    Derived from the spacing of the bars themselves rather than from a clock, so it needs
    no exchange calendar and copes with holidays and half-days on its own.
    """
    elapsed = df.groupby("symbol", sort=False)["ts"].diff().dt.total_seconds().div(60.0)
    new_session = (elapsed.isna() | (elapsed > window_minutes * 1.5)).astype(int)
    return new_session.groupby(df["symbol"], sort=False).cumsum()


def build_features(bars: pd.DataFrame, window_minutes: int = 1) -> pd.DataFrame:
    """Add the FEATURES columns to per-symbol, time-ordered `bars`.

    Needs INPUT_COLUMNS. Rows whose features cannot be computed — the first bars of each
    session, per the warm-up above — come back with NaN; `complete_rows` drops them.
    Also returns a `session` column numbering each symbol's trading days.
    """
    df = bars.sort_values(["symbol", "ts"]).copy()
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df["session"] = session_index(df, window_minutes)
    by_session = df.groupby(["symbol", "session"], sort=False)

    # Zero or missing would divide to inf; leave those rows undefined instead.
    prev_close = by_session["close"].shift(1).replace(0, np.nan)
    df["ret_1"] = df["close"] / prev_close - 1.0
    df["gap_pct"] = df["open"] / prev_close - 1.0
    df["range_pct"] = (df["high"] - df["low"]) / df["close"].replace(0, np.nan)

    def _roll(s: pd.Series):
        return s.rolling(TRAIL_WINDOW, min_periods=TRAIL_MIN_PERIODS)

    sma = by_session["close"].transform(lambda s: _roll(s).mean())
    df["sma_dev"] = df["close"] / sma.replace(0, np.nan) - 1.0

    vol_mean = by_session["volume"].transform(lambda s: _roll(s).mean())
    # A flat volume window gives std 0; undefined beats +/-inf.
    vol_std = by_session["volume"].transform(lambda s: _roll(s).std()).replace(0, np.nan)
    df["vol_zscore"] = (df["volume"] - vol_mean) / vol_std

    ret_std = (
        df.groupby(["symbol", "session"], sort=False)["ret_1"]
        .transform(lambda s: _roll(s).std())
        .replace(0, np.nan)
    )
    df["ret_z"] = df["ret_1"] / ret_std

    # `session` is kept, not dropped: the forecast layer needs it to keep a sequence and
    # its label inside one trading day, and recomputing it there would be a second copy of
    # the same rule waiting to disagree with this one.
    return df


def complete_rows(df: pd.DataFrame) -> pd.DataFrame:
    """Rows where every feature is defined — the only ones the model can score."""
    return df[df[FEATURES].notna().all(axis=1)]


def explain(raw_row: pd.Series, standardized: np.ndarray, top: int = 2) -> str:
    """Why this bar scored as it did: the features furthest from normal, in words.

    `standardized` is the row after the pipeline's scaler, so the features are directly
    comparable; the text itself quotes the raw value, which is what a reader wants.
    """
    order = np.argsort(-np.abs(standardized))[:top]
    parts = []
    for i in order:
        name = FEATURES[i]
        value = raw_row[name]
        if pd.notna(value):
            parts.append(_REASON[name](float(value)))
    return "; ".join(parts) if parts else "unusual combination of features"
