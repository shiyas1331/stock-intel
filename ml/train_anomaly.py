"""Day 5: fit the Isolation Forest that Day 6 scores inside Spark micro-batches.

    python -m ml.train_anomaly                     # fit on every 1m bar in Postgres
    python -m ml.train_anomaly --dry-run           # report only, write nothing
    python -m ml.train_anomaly --window-minutes 5  # fit on 5m bars instead

Reads price_bars, builds the features in ml/features.py, fits StandardScaler ->
IsolationForest as one pipeline, and saves it with the severity cut-points so the
scorer does not have to re-derive them.

Two choices worth knowing about:

* The split is by time, not random. Bars are a time series: a random split puts a bar's
  own neighbours in both halves, and since consecutive bars share a 20-bar average they
  are near-copies. The holdout would then look easy for reasons that say nothing about
  live behaviour. Last `--holdout-frac` of the week is held out instead, which is the
  same shape as the real job — fitted on the past, scoring what comes next.

* Severity comes from percentiles of the training scores, not from sklearn's own
  predict(). Isolation Forest has no labels to calibrate against, so "anomalous" is only
  ever a statement about rank within a distribution. Fixing the cut-points at training
  time keeps the alert rate steady and auditable; `predict()` would also flag a fixed
  fraction, but gives one undifferentiated class instead of three severities.
"""
import argparse
import sys
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
import psycopg2
import sklearn
from sklearn.ensemble import IsolationForest
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from common.config import PG_DSN
from ml.features import FEATURES, build_features, complete_rows, explain
from ml.score_anomaly import severity_for

BARS = """
SELECT symbol, ts, open, high, low, close, volume
FROM price_bars
WHERE window_minutes = %s
ORDER BY symbol, ts
"""

DEFAULT_OUT = "models/anomaly_iforest.joblib"


def load_bars(window_minutes: int) -> pd.DataFrame:
    with psycopg2.connect(PG_DSN) as conn, conn.cursor() as cur:
        cur.execute(BARS, (window_minutes,))
        rows = cur.fetchall()
        cols = [d[0] for d in cur.description]
    df = pd.DataFrame(rows, columns=cols)
    if not df.empty:
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
    return df


def time_split(df: pd.DataFrame, holdout_frac: float) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split on a single global timestamp, so no bar precedes its own training data."""
    if holdout_frac <= 0:
        return df, df.iloc[:0]
    cutoff = df["ts"].quantile(1.0 - holdout_frac)
    return df[df["ts"] <= cutoff], df[df["ts"] > cutoff]


def fit(train: pd.DataFrame, n_estimators: int, contamination: float,
        max_samples: int | str, seed: int) -> Pipeline:
    # The scaler does not change which splits a tree can make, but it puts every feature
    # on one scale, which is what makes the per-feature `reason` text comparable.
    pipe = Pipeline([
        ("scale", StandardScaler()),
        ("iforest", IsolationForest(
            n_estimators=n_estimators,
            contamination=contamination,
            max_samples=max_samples,
            random_state=seed,
            n_jobs=-1,
        )),
    ])
    pipe.fit(train[FEATURES].to_numpy(dtype=float))
    return pipe


def scores(pipe: Pipeline, df: pd.DataFrame) -> np.ndarray:
    """score_samples: lower is more anomalous. Unlike decision_function it carries no
    contamination offset, so the saved cut-points stay meaningful if that is retuned."""
    return pipe.score_samples(df[FEATURES].to_numpy(dtype=float))


def severity_thresholds(train_scores: np.ndarray, pcts: tuple[float, float, float]) -> dict:
    high, medium, low = pcts
    return {
        "HIGH": float(np.percentile(train_scores, high)),
        "MEDIUM": float(np.percentile(train_scores, medium)),
        "LOW": float(np.percentile(train_scores, low)),
    }


def _pct_table(name: str, s: np.ndarray) -> str:
    qs = [0.1, 0.5, 1, 2, 5, 25, 50, 100]
    vals = "  ".join(f"p{q:g}={np.percentile(s, q):+.4f}" for q in qs)
    return f"  {name:8s} n={len(s):<7d} {vals}"


def report(df: pd.DataFrame, train: pd.DataFrame, holdout: pd.DataFrame,
           pipe: Pipeline, train_scores: np.ndarray, holdout_scores: np.ndarray,
           thresholds: dict, top: int) -> None:
    print("\n=== features ===")
    desc = train[FEATURES].describe().T[["mean", "std", "min", "50%", "max"]]
    print(desc.to_string(float_format=lambda v: f"{v:+.5f}"))

    print("\n=== score distribution (lower = more anomalous) ===")
    print(_pct_table("train", train_scores))
    if len(holdout_scores):
        print(_pct_table("holdout", holdout_scores))

    print("\n=== severity cut-points (from training percentiles) ===")
    for name in ("HIGH", "MEDIUM", "LOW"):
        t = thresholds[name]
        tr = float((train_scores <= t).mean()) * 100
        line = f"  {name:6s} score <= {t:+.4f}   train {tr:5.2f}%"
        if len(holdout_scores):
            ho = float((holdout_scores <= t).mean()) * 100
            # A holdout rate far off the training rate means the score distribution
            # moved, and fixed cut-points would alert at the wrong rate live.
            line += f"   holdout {ho:5.2f}%"
        print(line)

    print(f"\n=== {top} most anomalous bars in the whole set ===")
    all_scores = scores(pipe, df)
    std = pipe.named_steps["scale"].transform(df[FEATURES].to_numpy(dtype=float))
    idx = np.argsort(all_scores)[:top]
    for rank, i in enumerate(idx, 1):
        row = df.iloc[i]
        sev = severity_for(float(all_scores[i]), thresholds)
        print(f"  {rank:2d}. {row['symbol']:<11s} {row['ts']:%Y-%m-%d %H:%M} UTC  "
              f"score={all_scores[i]:+.4f}  {sev or '-':<6s} close={row['close']:.2f}")
        print(f"      {explain(row, std[i])}")


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--window-minutes", type=int, default=1)
    ap.add_argument("--contamination", type=float, default=0.01,
                    help="fraction sklearn treats as outliers; affects predict(), "
                         "not the saved cut-points")
    ap.add_argument("--n-estimators", type=int, default=200)
    ap.add_argument("--max-samples", default="auto",
                    help="samples per tree: an int, or 'auto' for min(256, n)")
    ap.add_argument("--holdout-frac", type=float, default=0.2,
                    help="trailing fraction of the period held out; 0 disables")
    ap.add_argument("--severity-percentiles", type=float, nargs=3,
                    metavar=("HIGH", "MEDIUM", "LOW"), default=(0.5, 2.0, 5.0),
                    help="training-score percentiles for the three severities")
    ap.add_argument("--top", type=int, default=15,
                    help="how many of the most anomalous bars to print")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    args = ap.parse_args()

    max_samples = args.max_samples
    if max_samples != "auto":
        max_samples = int(max_samples)

    bars = load_bars(args.window_minutes)
    if bars.empty:
        sys.exit(f"No {args.window_minutes}m bars in price_bars. "
                 f"Run the producer and spark/stream_bars first.")

    featured = build_features(bars, args.window_minutes)
    df = complete_rows(featured)
    dropped = len(featured) - len(df)
    print(f"{len(bars)} bars, {bars['symbol'].nunique()} symbols, "
          f"{bars['ts'].min():%Y-%m-%d} to {bars['ts'].max():%Y-%m-%d}")
    print(f"{len(df)} scorable rows ({dropped} dropped: first bar of a symbol or session, "
          f"or a trailing window not yet full)")

    train, holdout = time_split(df, args.holdout_frac)
    if train.empty:
        sys.exit("Training split is empty — lower --holdout-frac.")
    print(f"train {len(train)} rows (to {train['ts'].max():%Y-%m-%d %H:%M}), "
          f"holdout {len(holdout)} rows")

    pipe = fit(train, args.n_estimators, args.contamination, max_samples, args.seed)
    train_scores = scores(pipe, train)
    holdout_scores = scores(pipe, holdout) if not holdout.empty else np.array([])
    thresholds = severity_thresholds(train_scores, tuple(args.severity_percentiles))

    report(df, train, holdout, pipe, train_scores, holdout_scores, thresholds, args.top)

    if args.dry_run:
        print("\n--dry-run: nothing written.")
        return

    artifact = {
        "pipeline": pipe,
        "features": FEATURES,
        "thresholds": thresholds,
        "severity_percentiles": list(args.severity_percentiles),
        "window_minutes": args.window_minutes,
        "contamination": args.contamination,
        "n_estimators": args.n_estimators,
        "seed": args.seed,
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "trained_rows": int(len(train)),
        "trained_symbols": sorted(train["symbol"].unique().tolist()),
        "train_span": [str(train["ts"].min()), str(train["ts"].max())],
        "sklearn_version": sklearn.__version__,
    }
    joblib.dump(artifact, args.out)
    print(f"\nSaved {args.out}  (fitted on {len(train)} rows, "
          f"sklearn {sklearn.__version__})")


if __name__ == "__main__":
    main()
