"""Latency and availability of the live pipeline, broken into legs that tune separately.

Day 12 of the plan asks for a live market-day run with latency logging. The numbers come
from three timestamps every bar already carries: `produced_at_ms` set by the producer,
`processed_at` set by Spark inside foreachBatch, and `inserted_at` defaulted by Postgres.

    python -m tools.latency_report                # today
    python -m tools.latency_report --date 2026-11-11

Three things it deliberately separates, because averaging them together describes nothing.

The first poll of a live run fetches everything the session has produced so far, so those
bars are minutes or hours old before the producer has even started. That is catch-up, not
pipeline latency.

A bar produced while the Spark job was not running waited on a dead pipeline, not a slow
one. Counting it as latency turns an outage into a p95 and hides the outage completely —
the first version of this script reported a p95 of 1003s on a run whose steady-state lag
never left the 190-198s band. Outages are found from gaps in `processed_at`: the job
commits a batch every trigger interval, so a long gap between consecutive batch times is
the job being absent. They are reported as downtime, with the bars they delayed excluded
from the latency figures.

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

# A gap between consecutive batch commit times longer than this means the job was not
# running. The default trigger is 10s, so this is an order of magnitude above normal and
# well clear of a batch that merely ran long.
GAP_S = 120

# Batch commit times, and how long since the previous one. Everything else keys off this.
OUTAGES = """
WITH batches AS (
    SELECT DISTINCT processed_at
    FROM price_bars
    WHERE window_minutes = %(window)s
      AND ts >= %(start)s AND ts < %(end)s
      AND processed_at IS NOT NULL AND produced_at_ms IS NOT NULL
)
SELECT lag(processed_at) OVER w AS gap_start,
       processed_at           AS gap_end,
       extract(epoch FROM processed_at - lag(processed_at) OVER w) AS seconds
FROM batches
WINDOW w AS (ORDER BY processed_at)
QUALIFY_PLACEHOLDER
"""

BARS = """
WITH l AS (
    SELECT (produced_at_ms / 1000.0) - extract(epoch FROM ts)         AS source_lag,
           extract(epoch FROM processed_at) - produced_at_ms / 1000.0 AS pipeline_lag,
           extract(epoch FROM inserted_at - processed_at)             AS write_lag,
           extract(epoch FROM inserted_at) - extract(epoch FROM ts)   AS e2e,
           to_timestamp(produced_at_ms / 1000.0)                      AS produced_at,
           processed_at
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
FROM l
WHERE NOT ({outage_pred})
GROUP BY 1
"""

# Bars the outages delayed, counted so the headline says what it left out.
DELAYED = """
SELECT count(*) FROM price_bars
WHERE window_minutes = %(window)s
  AND ts >= %(start)s AND ts < %(end)s
  AND produced_at_ms IS NOT NULL AND processed_at IS NOT NULL
  AND ({outage_pred})
"""

# Alerts on bars that were neither catch-up nor outage-delayed. An alert inherits the
# lateness of the bar that triggered it, so the others would report the backlog twice.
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
  AND NOT ({outage_pred})
"""

COVERAGE = """
SELECT count(DISTINCT symbol), count(*),
       min(ts AT TIME ZONE 'Asia/Kolkata'), max(ts AT TIME ZONE 'Asia/Kolkata')
FROM price_bars
WHERE window_minutes = %(window)s AND ts >= %(start)s AND ts < %(end)s
  AND produced_at_ms IS NOT NULL
"""


def _outage_predicate(outages: list[tuple], produced: str, processed: str
                      ) -> tuple[str, dict]:
    """SQL testing whether a bar waited on a stopped job.

    A bar is the outage's, not the pipeline's, when it already existed before the job came
    back and was only processed once it did. That catches both the bars produced during
    the gap and the ones produced just before it that the job never got to — and it keeps
    catching them while the backlog drains over the batches after the gap, which a test on
    the gap window alone would miss.

    The columns are named by the caller because each query exposes the two timestamps
    differently. Built with numbered parameters rather than interpolated timestamps, so
    the dates never go through string formatting.
    """
    if not outages:
        return "false", {}
    clauses, params = [], {}
    for i, (_start, end, _secs) in enumerate(outages):
        clauses.append(f"({produced} < %(o{i}e)s AND {processed} >= %(o{i}e)s)")
        params[f"o{i}e"] = end
    return " OR ".join(clauses), params


def _row(label: str, p50, p95=None) -> str:
    if p50 is None:
        return f"  {label:<46} —"
    tail = f"   p95 {p95:7.1f}s" if p95 is not None else ""
    return f"  {label:<46} {p50:7.1f}s{tail}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--date", help="trading day, YYYY-MM-DD (default: today, IST)")
    ap.add_argument("--window-minutes", type=int, default=1)
    ap.add_argument("--steady-state-seconds", type=int, default=STEADY_STATE_S)
    ap.add_argument("--gap-seconds", type=int, default=GAP_S,
                    help="gap between batch commits that counts as the job being down")
    args = ap.parse_args()

    day = (dt.date.fromisoformat(args.date) if args.date
           else dt.datetime.now(IST).date())
    # The NSE session, as the boundary for "this trading day".
    start = dt.datetime.combine(day, dt.time(9, 15), IST)
    end = dt.datetime.combine(day, dt.time(15, 31), IST)
    params = {"window": args.window_minutes, "start": start, "end": end,
              "steady": args.steady_state_seconds, "gap": args.gap_seconds}

    with psycopg2.connect(PG_DSN) as conn, conn.cursor() as cur:
        cur.execute(COVERAGE, params)
        symbols, bars, first, last = cur.fetchone()

        # Postgres has no QUALIFY, so the window result is filtered one level out.
        cur.execute(
            f"SELECT * FROM ({OUTAGES.replace('QUALIFY_PLACEHOLDER', '')}) g "
            f"WHERE g.seconds > %(gap)s ORDER BY g.gap_start", params)
        outages = cur.fetchall()

        bars_pred, pred_params = _outage_predicate(
            outages, "produced_at", "processed_at")
        delayed_pred, _ = _outage_predicate(
            outages, "to_timestamp(produced_at_ms / 1000.0)", "processed_at")
        alerts_pred, _ = _outage_predicate(
            outages, "to_timestamp(b.produced_at_ms / 1000.0)", "b.processed_at")
        p = {**params, **pred_params}
        cur.execute(BARS.format(outage_pred=bars_pred), p)
        phases = {steady: rest for steady, *rest in cur.fetchall()}
        cur.execute(DELAYED.format(outage_pred=delayed_pred), p)
        delayed = cur.fetchone()[0]
        cur.execute(ALERTS.format(outage_pred=alerts_pred), p)
        alert_n, alert_p50, alert_p95 = cur.fetchone()

    print(f"\nLive run — {day} · {args.window_minutes}-minute bars")
    if not bars:
        print("  nothing arrived through the pipeline on this day\n")
        return
    print(f"  {bars} bars across {symbols} symbols, {first} to {last}\n")

    if outages:
        session = (end - start).total_seconds()
        clipped = [(max(a, start), min(b, end)) for a, b, _ in outages]
        clipped = [(a, b) for a, b in clipped if b > a]
        down = sum((b - a).total_seconds() for a, b in clipped)
        print(f"  Pipeline down {len(clipped)}x for {down / 60:.0f} min of the "
              f"{session / 60:.0f}-minute session "
              f"({100 * (1 - down / session):.1f}% up):")
        for a, b in clipped:
            print(f"    {a.astimezone(IST):%H:%M} -> {b.astimezone(IST):%H:%M}"
                  f"  ({(b - a).total_seconds() / 60:.0f} min)")
        print(f"  {delayed} bars waited on a stopped job and are excluded below.\n")

    backlog = phases.get(False)
    if backlog:
        print(f"  First-poll catch-up: {backlog[0]} bars, already "
              f"{backlog[1] / 60:.0f} min old when sent — excluded below.\n")

    steady = phases.get(True)
    if not steady:
        print("  No steady-state bars yet: the run has not outlived its first poll.")
        return

    n, _src_p50, pipe_p50, pipe_p95, write_p50, e2e_p50, e2e_p95 = steady
    print(f"  Steady state ({n} bars, pipeline up)")
    print(_row("bar closes -> producer sends it", _src_p50))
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
