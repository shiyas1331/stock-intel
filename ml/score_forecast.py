"""Day 8: run the direction model over bars and write `forecasts`.

    from ml.score_forecast import ForecastScorer      # inside Spark's foreachBatch
    python -m ml.score_forecast --backfill            # score bars already in price_bars

Mirrors ml/score_anomaly.py: the model is loaded once per process, scoring happens in its
own transaction after the bars are committed, and the same sequence builder serves training
and serving so the two cannot disagree about window length or ordering.

One difference worth stating plainly. The anomaly score describes a bar that has already
happened; this is a claim about the future, and a weak one — measured at 51.83% against a
51.10% majority baseline, an edge that is not statistically significant (see PROJECT.md).
`prob_up` is therefore written out as-is rather than rounded into confident-looking
language, so anything downstream can show the uncertainty instead of hiding it.
"""
import argparse

import numpy as np
import pandas as pd
import psycopg2
import torch
from psycopg2.extras import execute_values

from common.config import PG_DSN
from ml.features import INPUT_COLUMNS, TRAIL_WINDOW
from ml.sequences import build_inference_windows
from ml.train_lstm import DirectionLSTM

DEFAULT_MODEL = "models/forecast_lstm.pt"

UPSERT = """
INSERT INTO forecasts (symbol, ts, horizon_min, direction, prob_up, model_version)
VALUES %s
ON CONFLICT (symbol, ts, horizon_min) DO UPDATE SET
    direction = EXCLUDED.direction,
    prob_up = EXCLUDED.prob_up,
    model_version = EXCLUDED.model_version
"""

BACKFILL_BARS = """
SELECT symbol, ts, open, high, low, close, volume
FROM price_bars
WHERE window_minutes = %(window)s
  AND (%(symbol)s::text IS NULL OR symbol = %(symbol)s)
ORDER BY symbol, ts
"""


class ForecastScorer:
    """Wraps the trained artifact. Build one per process and reuse it."""

    def __init__(self, path: str = DEFAULT_MODEL):
        art = torch.load(path, map_location="cpu", weights_only=False)
        self.seq_len = art["seq_len"]
        self.horizon = art["horizon"]
        self.window_minutes = art["window_minutes"]
        self.features = art["features"]
        self.mean = np.asarray(art["scaler_mean"], dtype=np.float32)
        self.std = np.asarray(art["scaler_std"], dtype=np.float32)
        self.horizon_min = self.horizon * self.window_minutes
        self.accuracy = next(
            (r["accuracy"] for r in art["results"] if r["name"].startswith("LSTM")), None)
        # Derived rather than stored, so an artifact trained before this file existed still
        # identifies itself. Changing shape or training length changes the string.
        self.version = (f"lstm-{self.seq_len}x{len(self.features)}"
                        f"-h{self.horizon}-e{art['best_epoch']}")

        self.model = DirectionLSTM(len(self.features), art["hidden"], art["layers"],
                                   art["dropout"])
        self.model.load_state_dict(art["state_dict"])
        self.model.eval()

    # Bars of lead-in a caller should read back: the window itself, plus the trailing
    # window the features need before the first of those bars is defined.
    @property
    def lookback(self) -> int:
        return self.seq_len + TRAIL_WINDOW

    def predict(self, bars: pd.DataFrame) -> pd.DataFrame:
        """symbol, ts, prob_up, direction for every bar with a complete window."""
        X, meta = build_inference_windows(bars, self.window_minutes, self.seq_len)
        if len(X) == 0:
            return pd.DataFrame(columns=["symbol", "ts", "prob_up", "direction"])
        scaled = ((X - self.mean) / self.std).astype(np.float32)
        with torch.no_grad():
            prob = torch.sigmoid(self.model(torch.from_numpy(scaled))).numpy()
        out = meta.copy()
        out["prob_up"] = prob.astype(float)
        out["direction"] = np.where(prob > 0.5, "UP", "DOWN")
        return out

    def score(self, cur, new: pd.DataFrame, hist: pd.DataFrame) -> int:
        """Forecast from the bars in `new`, using `hist` as lead-in. Returns rows written."""
        if new.empty:
            return 0
        frames = [f[INPUT_COLUMNS] for f in (hist, new) if not f.empty]
        combined = (
            pd.concat(frames, ignore_index=True)
            .drop_duplicates(subset=["symbol", "ts"], keep="last")
        )
        combined["ts"] = pd.to_datetime(combined["ts"], utc=True)

        predictions = self.predict(combined)
        if predictions.empty:
            return 0
        # Lead-in bars already have forecasts; only the batch's own bars are new.
        wanted = set(zip(new["symbol"], pd.to_datetime(new["ts"], utc=True)))
        predictions = predictions[
            [k in wanted for k in zip(predictions["symbol"], predictions["ts"])]]
        if predictions.empty:
            return 0

        rows = [
            (r.symbol, r.ts.to_pydatetime(), self.horizon_min, r.direction,
             float(r.prob_up), self.version)
            for r in predictions.itertuples(index=False)
        ]
        execute_values(cur, UPSERT, rows)
        return len(rows)


def backfill(model: str, dry_run: bool, symbol: str | None = None) -> int:
    """Forecast over stored bars. `symbol` restricts it to one, for a newly added stock
    whose history was batch-upserted rather than replayed through Kafka. Returns the
    number of forecasts written."""
    scorer = ForecastScorer(model)
    with psycopg2.connect(PG_DSN) as conn, conn.cursor() as cur:
        cur.execute(BACKFILL_BARS,
                    {"window": scorer.window_minutes, "symbol": symbol})
        bars = pd.DataFrame(cur.fetchall(), columns=INPUT_COLUMNS)
        if bars.empty:
            print(f"No {scorer.window_minutes}m bars in price_bars. Run the producer and "
                  f"`python -m spark.stream_bars --window-minutes {scorer.window_minutes}`.")
            return 0
        bars["ts"] = pd.to_datetime(bars["ts"], utc=True)

        predictions = scorer.predict(bars)
        print(f"{len(bars)} bars -> {len(predictions)} forecasts "
              f"({scorer.horizon_min} min ahead, model {scorer.version})")
        if predictions.empty:
            return 0
        up = (predictions["direction"] == "UP").mean() * 100
        print(f"  UP {up:.1f}%  DOWN {100 - up:.1f}%   "
              f"prob_up mean {predictions['prob_up'].mean():.3f} "
              f"min {predictions['prob_up'].min():.3f} "
              f"max {predictions['prob_up'].max():.3f}")
        if scorer.accuracy:
            print(f"  model's measured test accuracy: {scorer.accuracy}%")

        if dry_run:
            print("\n--dry-run: nothing written.")
            return 0
        written = scorer.score(cur, bars, bars.iloc[:0])
        conn.commit()
        print(f"\nWrote {written} forecasts.")
        return written


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backfill", action="store_true",
                    help="score bars already in price_bars instead of streaming")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if not args.backfill:
        ap.error("nothing to do: pass --backfill, or import ForecastScorer from the "
                 "Spark job for live scoring")
    backfill(args.model, args.dry_run)


if __name__ == "__main__":
    main()
