"""Isolation Forest scoring: price bars -> `alerts`.

Used two ways, both going through the same code so live and backfilled alerts agree:

    from ml.score_anomaly import AnomalyScorer     # inside Spark's foreachBatch
    python -m ml.score_anomaly --backfill          # score bars already in price_bars

The model is loaded once per process, never per micro-batch — deserialising the forest
for every batch would dominate the latency the project is measuring.

Alerts are de-duplicated with a per-symbol cooldown. A real event spans several
consecutive bars, so a single 1% move otherwise fires three to five HIGH alerts in a row
for one symbol, which reads as noise on a phone. Within the cooldown a symbol alerts
again only if the severity has gone *up*, so an escalating event still gets through.
"""
import argparse
import json
from datetime import timedelta

import joblib
import numpy as np
import pandas as pd
import psycopg2
from psycopg2.extras import Json, execute_values

from common.config import PG_DSN
from ml.features import (
    FEATURES, INPUT_COLUMNS, LOOKBACK, build_features, complete_rows, explain,
)

DEFAULT_MODEL = "models/anomaly_iforest.joblib"
DEFAULT_COOLDOWN_MINUTES = 15

SEVERITY_RANK = {"LOW": 1, "MEDIUM": 2, "HIGH": 3}

UPSERT = """
INSERT INTO alerts (symbol, ts, score, severity, reason, features)
VALUES %s
ON CONFLICT (symbol, ts) DO UPDATE SET
    score = EXCLUDED.score, severity = EXCLUDED.severity,
    reason = EXCLUDED.reason, features = EXCLUDED.features
"""

# The most recent alert per symbol, to apply the cooldown across micro-batches.
LAST_ALERTS = """
SELECT symbol, ts, severity FROM (
    SELECT symbol, ts, severity,
           row_number() OVER (PARTITION BY symbol ORDER BY ts DESC) AS rn
    FROM alerts WHERE symbol IN %s
) t WHERE rn = 1
"""


def severity_for(score: float, thresholds: dict) -> str | None:
    """The severity a score earns, or None when it is not an alert at all."""
    if score <= thresholds["HIGH"]:
        return "HIGH"
    if score <= thresholds["MEDIUM"]:
        return "MEDIUM"
    if score <= thresholds["LOW"]:
        return "LOW"
    return None


def read_last_alerts(cur, symbols: tuple) -> dict:
    cur.execute(LAST_ALERTS, (symbols,))
    out = {}
    for symbol, ts, severity in cur.fetchall():
        out[symbol] = (pd.Timestamp(ts).tz_convert("UTC"), severity)
    return out


class AnomalyScorer:
    """Wraps the fitted artifact. Build one per process and reuse it."""

    def __init__(self, path: str = DEFAULT_MODEL,
                 cooldown_minutes: int = DEFAULT_COOLDOWN_MINUTES):
        art = joblib.load(path)
        self.pipeline = art["pipeline"]
        self.thresholds = art["thresholds"]
        self.window_minutes = art["window_minutes"]
        self.trained_at = art["trained_at"]
        self.cooldown = timedelta(minutes=cooldown_minutes)
        if art["features"] != FEATURES:
            raise ValueError(
                f"{path} was fitted on {art['features']}, but ml.features now defines "
                f"{FEATURES}. Retrain with `python -m ml.train_anomaly`."
            )

    def _candidates(self, new: pd.DataFrame, hist: pd.DataFrame) -> pd.DataFrame:
        """Score the new bars and keep those past the LOW cut-point, before cooldown."""
        frames = [f[INPUT_COLUMNS] for f in (hist, new) if not f.empty]
        combined = (
            pd.concat(frames, ignore_index=True)
            .drop_duplicates(subset=["symbol", "ts"], keep="last")
        )
        combined["ts"] = pd.to_datetime(combined["ts"], utc=True)

        scored = complete_rows(build_features(combined, self.window_minutes))
        if scored.empty:
            return scored

        # History is lead-in only; an alert must belong to a bar from this batch.
        wanted = set(zip(new["symbol"], pd.to_datetime(new["ts"], utc=True)))
        scored = scored[[k in wanted for k in zip(scored["symbol"], scored["ts"])]]
        if scored.empty:
            return scored

        X = scored[FEATURES].to_numpy(dtype=float)
        scores = self.pipeline.score_samples(X)
        standardized = self.pipeline.named_steps["scale"].transform(X)

        out = scored.copy()
        out["score"] = scores
        out["severity"] = [severity_for(float(s), self.thresholds) for s in scores]
        out["reason"] = [
            explain(out.iloc[i], standardized[i]) for i in range(len(out))
        ]
        return out[out["severity"].notna()].sort_values(["symbol", "ts"])

    def _cooldown_filter(self, candidates: pd.DataFrame, last: dict) -> list:
        """Drop repeats of an ongoing event, keeping genuine escalations.

        `last` is updated as we go, so bars inside one batch suppress each other the
        same way they would across batches.
        """
        kept = []
        for row in candidates.itertuples(index=False):
            prev = last.get(row.symbol)
            if prev is not None:
                prev_ts, prev_sev = prev
                if (row.ts - prev_ts < self.cooldown
                        and SEVERITY_RANK[row.severity] <= SEVERITY_RANK[prev_sev]):
                    continue
            kept.append(row)
            last[row.symbol] = (row.ts, row.severity)
        return kept

    def score(self, cur, new: pd.DataFrame, hist: pd.DataFrame,
              last: dict | None = None) -> int:
        """Score `new`, write the surviving alerts, and return how many were written.

        `last` seeds the cooldown. Streaming leaves it None, so it is read from the table
        and the cooldown carries across micro-batches. A full recompute passes {} instead:
        it covers a contiguous history and must not be swayed by rows an earlier run
        wrote, or it would suppress alerts it is itself re-deriving.
        """
        if new.empty:
            return 0
        candidates = self._candidates(new, hist)
        if candidates.empty:
            return 0

        if last is None:
            last = read_last_alerts(cur, tuple(candidates["symbol"].unique()))
        kept = self._cooldown_filter(candidates, last)
        if not kept:
            return 0

        rows = [
            (
                r.symbol, r.ts.to_pydatetime(), float(r.score), r.severity, r.reason,
                Json({f: (None if pd.isna(getattr(r, f)) else round(float(getattr(r, f)), 6))
                      for f in FEATURES}),
            )
            for r in kept
        ]
        execute_values(cur, UPSERT, rows)
        return len(rows)


BACKFILL_BARS = """
SELECT symbol, ts, open, high, low, close, volume
FROM price_bars
WHERE window_minutes = %(window)s
  AND (%(symbol)s::text IS NULL OR symbol = %(symbol)s)
ORDER BY symbol, ts
"""


def backfill(model: str, cooldown: int, window_minutes: int, dry_run: bool,
             symbol: str | None = None) -> int:
    """Score stored bars, so a symbol has alert history without a full replay.

    `symbol` scores just that one, which is what the API needs after adding a stock: its
    history is batch-upserted into price_bars rather than replayed through Kafka, so no
    micro-batch ever scores it and the Alerts tab stayed empty until someone ran this by
    hand. Returns the number of alerts written.
    """
    scorer = AnomalyScorer(model, cooldown)
    with psycopg2.connect(PG_DSN) as conn, conn.cursor() as cur:
        cur.execute(BACKFILL_BARS, {"window": window_minutes, "symbol": symbol})
        bars = pd.DataFrame(cur.fetchall(), columns=INPUT_COLUMNS)
        if bars.empty:
            print(f"No {window_minutes}m bars to score.")
            return 0
        bars["ts"] = pd.to_datetime(bars["ts"], utc=True)

        empty = bars.iloc[:0]
        candidates = scorer._candidates(bars, empty)
        print(f"{len(bars)} bars -> {len(candidates)} past the LOW cut-point")
        if candidates.empty:
            return 0

        kept = scorer._cooldown_filter(candidates, {})
        print(f"{len(kept)} after the {cooldown}-minute cooldown "
              f"({len(candidates) - len(kept)} suppressed as repeats)")
        by_sev = pd.Series([r.severity for r in kept]).value_counts()
        print("  " + "  ".join(f"{k}={v}" for k, v in by_sev.items()))

        if dry_run:
            print("\n--dry-run: nothing written.")
            return 0
        written = scorer.score(cur, bars, empty, last={})
        conn.commit()
        print(f"\nWrote {written} alerts.")
        return written


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backfill", action="store_true",
                    help="score bars already in price_bars instead of streaming")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--window-minutes", type=int, default=1)
    ap.add_argument("--cooldown-minutes", type=int, default=DEFAULT_COOLDOWN_MINUTES)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.backfill:
        ap.error("nothing to do: pass --backfill, or import AnomalyScorer from the "
                 "Spark job for live scoring")
    backfill(args.model, args.cooldown_minutes, args.window_minutes, args.dry_run)


if __name__ == "__main__":
    main()
