"""Read-only API over the pipeline's output tables.

    uvicorn api.main:app --reload --host 0.0.0.0 --port 8000

Prices (Day 4), plus alerts and news sentiment (Day 6) so the app can reach what the
pipeline already produces. Forecasts arrive with the LSTM; the WebSocket push of Day 9 is
still outstanding, and until then the app polls.

Every list endpoint takes `limit` and an optional `symbol`, because the app needs both the
cross-market view for its tabs and the single-symbol view for a detail screen, and one
query shape serving both keeps the surface small.

Endpoints are plain `def`, not `async def`, on purpose: psycopg2 is a blocking driver, so
FastAPI runs them in its threadpool instead of stalling the event loop.
"""
from contextlib import contextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from psycopg2.pool import ThreadedConnectionPool

from common.config import PG_DSN, load_watchlist

DEFAULT_WINDOW = 1

app = FastAPI(title="Stock Intel API", version="0.1.0")

# The RN app talks to this over the LAN, and Expo web would be a browser origin.
# Wide open is fine for a local dev API that only ever serves read-only market data.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)

_pool: ThreadedConnectionPool | None = None


@app.on_event("startup")
def _open_pool() -> None:
    global _pool
    _pool = ThreadedConnectionPool(minconn=1, maxconn=8, dsn=PG_DSN)


@app.on_event("shutdown")
def _close_pool() -> None:
    if _pool is not None:
        _pool.closeall()


@contextmanager
def _cursor():
    if _pool is None:
        raise HTTPException(503, "database pool not ready")
    conn = _pool.getconn()
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    finally:
        _pool.putconn(conn)


def _rows(cur) -> list[dict]:
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


LATEST = """
WITH ranked AS (
    SELECT symbol, ts, open, high, low, close, volume, sma_5, sma_20, vol_zscore,
           row_number() OVER (PARTITION BY symbol ORDER BY ts DESC) AS rn
    FROM price_bars
    WHERE window_minutes = %s
)
SELECT l.symbol, l.ts, l.open, l.high, l.low, l.close, l.volume,
       l.sma_5, l.sma_20, l.vol_zscore, p.close AS prev_close
FROM ranked l
LEFT JOIN ranked p ON p.symbol = l.symbol AND p.rn = 2
WHERE l.rn = 1
ORDER BY l.symbol
"""

SERIES = """
SELECT ts, open, high, low, close, volume, sma_5, sma_20, vol_zscore
FROM price_bars
WHERE symbol = %s AND window_minutes = %s
ORDER BY ts DESC
LIMIT %s
"""


def _change_pct(close, prev_close):
    if close is None or not prev_close:
        return None
    return round((close - prev_close) / prev_close * 100, 3)


@app.get("/health")
def health() -> dict:
    """Liveness plus a real database round-trip, so a green check means the whole path works."""
    with _cursor() as cur:
        cur.execute("SELECT count(*) FROM price_bars")
        bars = cur.fetchone()[0]
    return {"status": "ok", "price_bars": bars}


@app.get("/symbols")
def symbols() -> dict:
    return {"symbols": [
        {"symbol": s["symbol"], "name": s["name"]} for s in load_watchlist()
    ]}


@app.get("/prices/latest")
def latest(window_minutes: int = Query(DEFAULT_WINDOW, ge=1)) -> dict:
    """The most recent bar for every symbol — what the app's list screen renders."""
    with _cursor() as cur:
        cur.execute(LATEST, (window_minutes,))
        rows = _rows(cur)
    for r in rows:
        r["change_pct"] = _change_pct(r["close"], r.pop("prev_close"))
    return {"window_minutes": window_minutes, "count": len(rows), "bars": rows}


ALERTS = """
SELECT symbol, ts, score, severity, reason, features, created_at
FROM alerts
WHERE (%(symbol)s IS NULL OR symbol = %(symbol)s)
  AND (%(severity)s IS NULL OR severity = %(severity)s)
ORDER BY ts DESC
LIMIT %(limit)s
"""

NEWS = """
SELECT symbol, title, source, url, published_at, sentiment_label, sentiment_score, relevant
FROM news
WHERE (%(symbol)s IS NULL OR symbol = %(symbol)s)
  AND (NOT %(scored_only)s OR sentiment_label IS NOT NULL)
  AND (NOT %(relevant_only)s OR relevant)
  AND (%(label)s IS NULL OR sentiment_label = %(label)s)
ORDER BY published_at DESC NULLS LAST, id DESC
LIMIT %(limit)s
"""

# One row per symbol for the list screen: how it feels and whether it is misbehaving.
#
# `relevant` is enforced here and not left to the caller. This average is what objective 3
# correlates against price moves, and a headline filed under a symbol it never mentions
# moves the average without being about the company — the whole reason the flag exists.
SENTIMENT_SUMMARY = """
SELECT n.symbol,
       count(*)                                   AS headlines,
       avg(n.sentiment_score)                     AS avg_polarity,
       count(*) FILTER (WHERE n.sentiment_label = 'positive') AS positive,
       count(*) FILTER (WHERE n.sentiment_label = 'negative') AS negative,
       count(*) FILTER (WHERE n.sentiment_label = 'neutral')  AS neutral
FROM news n
WHERE n.sentiment_label IS NOT NULL AND n.relevant
GROUP BY n.symbol
ORDER BY n.symbol
"""


@app.get("/alerts")
def alerts(
    symbol: str | None = None,
    severity: str | None = Query(None, pattern="^(HIGH|MEDIUM|LOW)$"),
    limit: int = Query(50, ge=1, le=500),
) -> dict:
    """Anomaly alerts, newest first. `severity` filters to one band."""
    params = {"symbol": symbol.upper() if symbol else None,
              "severity": severity, "limit": limit}
    with _cursor() as cur:
        cur.execute(ALERTS, params)
        rows = _rows(cur)
    return {"count": len(rows), "alerts": rows}


@app.get("/news")
def news(
    symbol: str | None = None,
    label: str | None = Query(None, pattern="^(positive|negative|neutral)$"),
    scored_only: bool = True,
    relevant_only: bool = True,
    limit: int = Query(50, ge=1, le=500),
) -> dict:
    """Headlines with FinBERT sentiment. `sentiment_score` is signed polarity, [-1, 1].

    Off-topic rows are hidden by default. `relevant_only=false` returns them too, which is
    what the relevance measurement in the report is drawn from.
    """
    params = {"symbol": symbol.upper() if symbol else None, "label": label,
              "scored_only": scored_only, "relevant_only": relevant_only, "limit": limit}
    with _cursor() as cur:
        cur.execute(NEWS, params)
        rows = _rows(cur)
    return {"count": len(rows), "news": rows}


# Per-symbol alert counts, so the price list can show which symbols are misbehaving
# without the client having to hold every alert row to count them itself.
ALERT_SUMMARY = """
SELECT symbol,
       count(*)                                     AS total,
       count(*) FILTER (WHERE severity = 'HIGH')    AS high,
       count(*) FILTER (WHERE severity = 'MEDIUM')  AS medium,
       count(*) FILTER (WHERE severity = 'LOW')     AS low,
       max(ts)                                      AS latest_ts
FROM alerts
GROUP BY symbol
ORDER BY symbol
"""


@app.get("/alerts/summary")
def alert_summary() -> dict:
    """How many alerts each symbol has, by severity."""
    with _cursor() as cur:
        cur.execute(ALERT_SUMMARY)
        rows = _rows(cur)
    return {"count": len(rows), "symbols": rows}


@app.get("/sentiment/summary")
def sentiment_summary() -> dict:
    """Per-symbol sentiment, for badges on the price list."""
    with _cursor() as cur:
        cur.execute(SENTIMENT_SUMMARY)
        rows = _rows(cur)
    for r in rows:
        r["avg_polarity"] = round(float(r["avg_polarity"]), 4)
    return {"count": len(rows), "symbols": rows}


@app.get("/prices/{symbol}")
def series(
    symbol: str,
    limit: int = Query(120, ge=1, le=2000),
    window_minutes: int = Query(DEFAULT_WINDOW, ge=1),
) -> dict:
    """Recent bars for one symbol, oldest first so a chart can plot them directly."""
    with _cursor() as cur:
        cur.execute(SERIES, (symbol.upper(), window_minutes, limit))
        rows = _rows(cur)
    if not rows:
        raise HTTPException(404, f"no bars for {symbol.upper()}")
    rows.reverse()
    return {"symbol": symbol.upper(), "window_minutes": window_minutes,
            "count": len(rows), "bars": rows}
