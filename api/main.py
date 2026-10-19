"""Minimal read-only API over `price_bars`, for the Day 4 end-to-end slice.

    uvicorn api.main:app --reload --host 0.0.0.0 --port 8000

Day 9 replaces this with the full REST + WebSocket surface (alerts, sentiment, forecast).
Until then it answers two questions: what is every stock doing right now, and what has one
stock been doing recently.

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
