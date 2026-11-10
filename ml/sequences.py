"""Day 7: turn bars into (sequence, direction) pairs for the forecast model.

Shared by training and, from Day 8, live inference — the same reason ml/features.py is
shared by the anomaly layer. A sequence model is especially unforgiving here: if training
and serving disagree about window length, ordering or scaling, the error is silent.

Two rules do most of the work:

* A window and its label stay inside one trading session. NSE closes overnight, so a
  window spanning the break would feed the model a 17-hour jump as though it were five
  minutes, and a label read across the break would be answering a different question.
* Windows are built by position within a session and then checked against the clock. The
  session splitter already cuts on any gap longer than one bar, so rows inside a session
  should be contiguous — but "should be" is not "are", and a silently short window would
  train the model on a time axis that does not exist.
"""
import glob

import numpy as np
import pandas as pd

from common.config import HISTORY_DIR
from ml.features import FEATURES, INPUT_COLUMNS, build_features, complete_rows

# 24 bars of 5 minutes: two hours of context, which covers the morning or the afternoon of
# a session without spanning both.
SEQ_LEN = 24
# 3 bars = 15 minutes ahead, per the project's forecast definition.
HORIZON = 3


def load_history(interval: str = "5m", symbols: list[str] | None = None) -> pd.DataFrame:
    """Read the downloaded bars. Training reads these, not price_bars.

    price_bars holds only 1-minute rows today, and the saved 5-minute history covers 60
    trading days against the 1-minute history's 7 — for a sequence model that difference
    matters far more than reading through the live table would.
    """
    frames = []
    for path in sorted(glob.glob(str(HISTORY_DIR / interval / "*.parquet"))):
        frame = pd.read_parquet(path)
        if symbols is None or frame["symbol"].iloc[0] in symbols:
            frames.append(frame)
    if not frames:
        raise FileNotFoundError(
            f"No {interval} history in {HISTORY_DIR / interval}. "
            f"Run: python -m ingestion.download_history")
    bars = pd.concat(frames, ignore_index=True)
    bars["ts"] = pd.to_datetime(bars["ts"], utc=True)
    return bars[INPUT_COLUMNS].sort_values(["symbol", "ts"]).reset_index(drop=True)


def build_dataset(bars: pd.DataFrame, window_minutes: int = 5,
                  seq_len: int = SEQ_LEN, horizon: int = HORIZON):
    """(X, y, meta) where X is (n, seq_len, n_features) and y is 1 for UP.

    meta carries symbol and the timestamp of the window's last bar, which is what a
    forecast row is keyed on and what the time-ordered split needs.
    """
    featured = complete_rows(build_features(bars, window_minutes))
    step = pd.Timedelta(minutes=window_minutes)

    xs, ys, syms, stamps, ties, ragged = [], [], [], [], 0, 0
    for (symbol, _), group in featured.groupby(["symbol", "session"], sort=False):
        group = group.sort_values("ts")
        values = group[FEATURES].to_numpy(dtype=np.float32)
        closes = group["close"].to_numpy(dtype=np.float64)
        times = group["ts"].to_numpy()
        n = len(group)

        # `last` is the window's final bar; the label looks `horizon` bars past it, so the
        # loop stops early enough that the answer is still inside this session.
        for last in range(seq_len - 1, n - horizon):
            start = last - seq_len + 1
            span = pd.Timestamp(times[last]) - pd.Timestamp(times[start])
            if span != step * (seq_len - 1):
                ragged += 1
                continue
            if pd.Timestamp(times[last + horizon]) - pd.Timestamp(times[last]) != step * horizon:
                ragged += 1
                continue
            future, now = closes[last + horizon], closes[last]
            if future == now:
                # A dead-flat 15 minutes is neither UP nor DOWN. Forcing it into a class
                # would teach the model to call direction on bars that had none.
                ties += 1
                continue
            xs.append(values[start:last + 1])
            ys.append(1 if future > now else 0)
            syms.append(symbol)
            stamps.append(pd.Timestamp(times[last]))

    if not xs:
        raise ValueError("No usable sequences — check seq_len/horizon against the data.")

    meta = pd.DataFrame({"symbol": syms, "ts": stamps})
    meta["date"] = meta["ts"].dt.tz_convert("Asia/Kolkata").dt.date
    return np.stack(xs), np.array(ys, dtype=np.int64), meta, {"ties": ties, "ragged": ragged}


def build_inference_windows(bars: pd.DataFrame, window_minutes: int = 5,
                            seq_len: int = SEQ_LEN):
    """(X, meta) for every bar that has a complete window ending on it.

    The training builder cannot be reused directly: it needs `horizon` bars *after* the
    window to form a label, so it refuses to produce a window for the most recent bar —
    which is the only one live inference cares about.
    """
    featured = complete_rows(build_features(bars, window_minutes))
    step = pd.Timedelta(minutes=window_minutes)

    xs, syms, stamps = [], [], []
    for (symbol, _), group in featured.groupby(["symbol", "session"], sort=False):
        group = group.sort_values("ts")
        values = group[FEATURES].to_numpy(dtype=np.float32)
        times = group["ts"].to_numpy()
        for last in range(seq_len - 1, len(group)):
            start = last - seq_len + 1
            if pd.Timestamp(times[last]) - pd.Timestamp(times[start]) != step * (seq_len - 1):
                continue
            xs.append(values[start:last + 1])
            syms.append(symbol)
            stamps.append(pd.Timestamp(times[last]))

    if not xs:
        return np.empty((0, seq_len, len(FEATURES)), dtype=np.float32), pd.DataFrame(
            {"symbol": [], "ts": []})
    return np.stack(xs), pd.DataFrame({"symbol": syms, "ts": stamps})


def split_by_date(meta: pd.DataFrame, train_frac: float = 0.7, val_frac: float = 0.15):
    """Time-ordered split on whole trading days.

    Never random: consecutive windows overlap by seq_len-1 bars, so a random split puts
    near-copies of the same window in train and test and the test score stops meaning
    anything. Splitting on whole days also keeps a single session from straddling two sets.
    """
    days = np.array(sorted(meta["date"].unique()))
    n_train = int(len(days) * train_frac)
    n_val = int(len(days) * val_frac)
    train_days = set(days[:n_train])
    val_days = set(days[n_train:n_train + n_val])
    test_days = set(days[n_train + n_val:])
    return (
        meta["date"].isin(train_days).to_numpy(),
        meta["date"].isin(val_days).to_numpy(),
        meta["date"].isin(test_days).to_numpy(),
    )
