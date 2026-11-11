"""Latency of the live pipeline, broken into the legs that can be tuned separately.

Day 12 of the plan asks for a live market-day run with latency logging. The numbers it
prints come from three timestamps every bar already carries: `produced_at_ms` set by the
producer, `processed_at` set by Spark inside foreachBatch, and `inserted_at` defaulted by
Postgres.

Run it against a trading day:

    python -m tools.latency_report                # today
    python -m tools.latency_report --date 2026-11-11

Two things it deliberately separates.

The first poll of a live run fetches everything the session has produced so far, so those
bars are minutes or hours old before the producer has even started. Averaging them in
would describe the catch-up rather than the pipeline, so they are reported apart from the
steady state and excluded from the headline figure.

The event-time leg is not the pipeline's doing. yfinance publishes a bar some time after
it closes, and the producer deliberately skips the bar still forming; that cost belongs to
the data source and no amount of tuning here removes it.
"""
from __future__ import annotations

import argparse
import datetime as dt

import psycopg2

from common.config import PG_DSN

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

# A bar the producer sent within this many seconds of its own event time was sent live
# rather than swept up in the catch-up poll.
STEADY_STATE_S = 180

BARS = """
WITH l AS (
    SELECT symbol, ts,
           (produced_at_ms / 1000.0) - extract(epoch FROM ts)         AS source_lag,
           extract(epoch FROM processed_at) - produced_at_ms / 1000.0 AS pipeline_lag,
           extract(epoch FROM inserted_at - processed_at)             AS write_lag,
           extract(epoch FROM inserted_at) - extract(epoch FROM ts)   AS e2e
    FROM price_bars
    WHERE window_minutes = %(window)s
      AND ts >= %(start)s AND ts < %(end)s
      AND produced_at_ms IS NOT NULL AND processed_at IS NOT NULL
)
SELECT (source_lag < %(steady)s) AS steady,
       count(*),
       percentile_cont(0.5)  WITHIN GROUP (ORDER BY source_lag)   AS src_p50,
       percentile_cont(0.5)  WITHIN GROUP (ORDER BY pipeline_lag) AS pipe_p50,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY pipeline_lag) AS pipe_p95,
       percentile_cont(0.5)  WITHIN GROUP (ORDER BY write_lag)    AS write_p50,
       percentile_cont(0.5)  WITHIN GROUP (ORDER BY e2e)          AS e2e_p50,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY e2e)          AS e2e_p95
FROM l GROUP BY 1
"""

# Alerts on steady-state bars only. An alert inherits the lateness of the bar that
# triggered it, so counting the catch-up ones would report the backlog twice.
ALERTS = """
SELECT count(*),
       percentile_cont(0.5)  WITHIN GROUP (ORDER BY extract(epoch FROM a.created_at - a.ts)),
       percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM a.created_at - a.ts))
FROM alerts a
JOIN price_bars b
  ON b.symbol = a.symbol AND b.ts = a.ts AND b.window_minutes = %(window)s
WHERE a.ts >= %(start)s AND a.ts < %(end)s
  AND b.produced_at_ms IS NOT NULL
  AND (b.produced_at_ms / 1000.0) - extract(epoch FROM b.ts) < %(steady)s
"""

COVERAGE = """
SELECT count(DISTINCT symbol), count(*),
       min(ts) AT TIME ZONE 'Asia/Kolkata', max(ts) AT TIME ZONE 'Asia/Kolkata'
FROM price_bars
WHERE window_minutes = %(window)s AND ts >= %(start)s AND ts < %(end)s
  AND produced_at_ms IS NOT NULL
"""


def _row(label: str, p50, p95=None) -> str:
    if p50 is None:
        return f"  {label:<46} —"
    tail = f"   p95 {p95:7.1f}s" if p95 is not None else ""
    return f"  {label:<46} {p50:7.1f}s{tail}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--date", help="trading day, YYYY-MM-DD (default: today, IST)")
    ap.add_argument("--window-minutes", type=int, default=1)
    ap.add_argument("--steady-state-seconds", type=int, default=STEADY_STATE_S)
    args = ap.parse_args()

    day = (dt.date.fromisoformat(args.date) if args.date
           else dt.datetime.now(IST).date())
    # The NSE session, as the boundary for "this trading day".
    start = dt.datetime.combine(day, dt.time(9, 15), IST)
    end = dt.datetime.combine(day, dt.time(15, 31), IST)
    params = {"window": args.window_minutes, "start": start, "end": end,
              "steady": args.steady_state_seconds}

    with psycopg2.connect(PG_DSN) as conn, conn.cursor() as cur:
        cur.execute(COVERAGE, params)
        symbols, bars, first, last = cur.fetchone()
        cur.execute(BARS, params)
        phases = {steady: rest for steady, *rest in cur.fetchall()}
        cur.execute(ALERTS, params)
        alert_n, alert_p50, alert_p95 = cur.fetchone()

    print(f"\nLive run — {day} · {args.window_minutes}-minute bars")
    print(f"  {bars} bars across {symbols} symbols, {first} to {last}\n"
          if bars else "  nothing arrived through the pipeline on this day\n")
    if not bars:
        return

    backlog = phases.get(False)
    if backlog:
        print(f"  First-poll catch-up: {backlog[0]} bars, already "
              f"{backlog[1] / 60:.0f} min old when sent — excluded below.\n")

    steady = phases.get(True)
    if not steady:
        print("  No steady-state bars yet: the run has not outlived its first poll.")
        return

    n, src_p50, pipe_p50, pipe_p95, write_p50, e2e_p50, e2e_p95 = steady
    print(f"  Steady state ({n} bars)")
    print(_row("bar closes -> producer sends it", src_p50))
    print(_row("producer -> Spark has processed it", pipe_p50, pipe_p95))
    # Reported for completeness, but it measures a Spark clock against a Postgres one:
    # anything within a second of zero is skew between the two, not work being done.
    print(_row("Spark -> row committed in Postgres", write_p50)
          + ("   (clock skew)" if abs(write_p50) < 1 else ""))
    print(_row("end to end, bar close -> readable", e2e_p50, e2e_p95))
    if alert_n:
        print(_row(f"bar close -> alert written ({alert_n} alerts)",
                   alert_p50, alert_p95))

    print("\n  The middle leg is dominated by the watermark, which holds a window open"
          "\n  for late data before emitting it. Lower --watermark-minutes to trade"
          "\n  tolerance for latency.\n")


if __name__ == "__main__":
    main()
