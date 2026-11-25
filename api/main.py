"""Read-only API over the pipeline's output tables.

    uvicorn api.main:app --reload --host 0.0.0.0 --port 8000

Prices (Day 4), alerts and news sentiment (Day 6), and the direction forecast and outlook
label (Day 8). The WebSocket push of Day 9 is still outstanding; until then the app polls.

Every list endpoint takes `limit` and an optional `symbol`, because the app needs both the
cross-market view for its tabs and the single-symbol view for a detail screen, and one
query shape serving both keeps the surface small.

Endpoints are plain `def`, not `async def`, on purpose: psycopg2 is a blocking driver, so
FastAPI runs them in its threadpool instead of stalling the event loop.
"""
import json
from contextlib import contextmanager
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from fastapi.middleware.cors import CORSMiddleware
from psycopg2.pool import ThreadedConnectionPool

from api.summarize import build_summary
from common.config import PG_DSN
from common.config import HISTORY_DIR
from common.symbols import (add_symbol, derive_aliases, load_symbols,
                            retarget_symbol, seed_from_yaml,
                            set_enabled, set_history_status)

# Written beside the model when it is trained. Read as JSON so the API stays free of torch
# just to quote a number; if it is missing the outlook still works, it simply cannot say
# how accurate the forecast has been.
MODEL_META_PATH = Path(__file__).resolve().parents[1] / "models" / "forecast_lstm.json"


def _model_meta() -> dict:
    try:
        meta = json.loads(MODEL_META_PATH.read_text())
    except (OSError, ValueError):
        return {}
    lstm = next((r for r in meta.get("results", []) if r["name"].startswith("LSTM")), None)
    return {"version": meta.get("version"), "horizon_min": meta.get("horizon_min"),
            "accuracy_pct": lstm["accuracy"] if lstm else None,
            "auc": lstm["auc"] if lstm else None,
            "beats_majority_baseline": next(
                (not c["significant"] for c in meta.get("comparisons", [])
                 if c["against"].startswith("majority")), None) is False}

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
    # A fresh database comes up with the YAML's fifteen rather than an empty watchlist.
    seed_from_yaml()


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


# Removing a stock from the watchlist disables its row rather than deleting anything, so
# every query that enumerates symbols has to honour the flag — otherwise a removed stock
# keeps its place in the lists, because its bars and alerts are all still there. Queries
# that take one symbol from the caller are exempt: asking for a specific stock is not the
# same as browsing the watchlist, and a chart someone deep-linked into should still draw.
ON_WATCHLIST = "symbol IN (SELECT symbol FROM symbols WHERE enabled)"

LATEST = """
WITH ranked AS (
    SELECT symbol, ts, open, high, low, close, volume, sma_5, sma_20, vol_zscore,
           row_number() OVER (PARTITION BY symbol ORDER BY ts DESC) AS rn
    FROM price_bars
    WHERE window_minutes = %s AND {on_watchlist}
)
SELECT l.symbol, l.ts, l.open, l.high, l.low, l.close, l.volume,
       l.sma_5, l.sma_20, l.vol_zscore, p.close AS prev_close
FROM ranked l
LEFT JOIN ranked p ON p.symbol = l.symbol AND p.rn = 2
WHERE l.rn = 1
ORDER BY l.symbol
""".format(on_watchlist=ON_WATCHLIST)

# Last N closes per symbol, oldest first — just enough to draw a sparkline beside each
# row. Returned with the list rather than as a second endpoint, so the list screen still
# costs one request.
SPARKS = """
SELECT symbol, ts, close FROM (
    SELECT symbol, ts, close,
           row_number() OVER (PARTITION BY symbol ORDER BY ts DESC) AS rn
    FROM price_bars WHERE window_minutes = %(window)s AND {on_watchlist}
) t WHERE rn <= %(points)s
ORDER BY symbol, ts
""".format(on_watchlist=ON_WATCHLIST)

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


class NewSymbol(BaseModel):
    """What the client must supply to add a stock.

    Only `symbol` is required. `yahoo` defaults to the NSE suffix, since this is an Indian
    market project and typing "RELIANCE.NS" every time is friction for no benefit — but it
    stays overridable, because the exchange suffix is exactly the thing that differs for
    anything outside NSE.
    """
    symbol: str = Field(
        min_length=1, max_length=20, pattern=r"^[A-Za-z0-9&.\-]+$",
        description="Exchange ticker, no spaces — e.g. TATAPOWER, not 'Tata Power'. "
                    "Use /symbols/search to resolve a company name to its ticker.")
    name: str | None = Field(default=None, max_length=120)
    yahoo: str | None = Field(default=None, max_length=40)
    aliases: list[str] = Field(default_factory=list)
    exclude: list[str] = Field(default_factory=list)


def _download_history(symbol: str, yahoo: str, name: str) -> None:
    """Fetch this symbol's bars, then record whether it worked.

    Runs after the response has been sent. yfinance is imported here rather than at module
    scope so the API does not pull it in at startup just to serve prices, and because a
    bad ticker should surface as a `failed` row the client can show, not an import-time
    problem.
    """
    try:
        from ingestion.download_history import download

        stock = {"symbol": symbol, "yahoo": yahoo, "name": name}
        got = False
        for interval in ("5m", "1m"):
            try:
                download(interval, [stock])
            except Exception as exc:  # noqa: BLE001 - one interval failing is survivable
                print(f"{symbol}: {interval} download failed: {exc!r}", flush=True)
            if (HISTORY_DIR / interval / f"{symbol}.parquet").exists():
                got = True
        if got:
            set_history_status(symbol, "ready")
            _publish_history(symbol)
        else:
            # Far and away the likeliest cause: the ticker does not exist on Yahoo.
            set_history_status(symbol, "failed",
                               f"Yahoo returned no bars for {yahoo}. Check the ticker.")
    except Exception as exc:  # noqa: BLE001
        set_history_status(symbol, "failed", str(exc)[:400])


def _publish_history(symbol: str) -> None:
    """Write the freshly downloaded history into price_bars, as a batch.

    Downloading only puts a Parquet file on disk; without this the row sat at "waiting for
    the first bars" forever, because nothing carried it into the pipeline.

    Deliberately a batch upsert rather than a Kafka replay. The streaming job carries a
    watermark, and once it has seen bars from today it discards anything older as late
    data — which is right for a live stream and fatal for a backfill, since a newly added
    symbol's history is weeks old by definition. Publishing to the topic looked like it
    worked and then silently produced nothing. Live bars still flow through Kafka and
    Spark; only the initial catch-up is batched.
    """
    try:
        from ingestion.backfill import backfill

        for interval in ("1m", "5m"):
            try:
                written = backfill(symbol, interval)
                print(f"{symbol}: {written} {interval} bars written", flush=True)
            except FileNotFoundError:
                continue
    except Exception as exc:  # noqa: BLE001 - the symbol is still added and downloadable
        print(f"{symbol}: could not backfill: {exc!r}", flush=True)
        return

    _score_history(symbol)


def _score_history(symbol: str) -> None:
    """Run the two models over the history just written, for this symbol only.

    Writing the bars is not enough. Alerts and forecasts are produced by the models as
    Spark scores each micro-batch, and the history above is batch-upserted rather than
    replayed through Kafka — deliberately, see _publish_history. So nothing ever scored
    it: a freshly added stock showed its price chart and then an empty Alerts tab and a
    "no forecast yet" outlook, which reads as the feature being broken rather than as the
    data simply never having been scored.

    Imported here, not at module scope, so the API does not load scikit-learn and PyTorch
    at startup merely to serve prices. Each model is caught separately: scoring is a nice
    extra on top of a successful add, and must never turn one into a failure.
    """
    try:
        from ml.score_anomaly import DEFAULT_COOLDOWN_MINUTES, DEFAULT_MODEL
        from ml.score_anomaly import backfill as score_alerts

        n = score_alerts(DEFAULT_MODEL, DEFAULT_COOLDOWN_MINUTES, 1, False, symbol=symbol)
        print(f"{symbol}: {n} alerts scored from history", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"{symbol}: alert scoring failed: {exc!r}", flush=True)

    try:
        from ml.score_forecast import DEFAULT_MODEL as FORECAST_MODEL
        from ml.score_forecast import backfill as score_forecasts

        n = score_forecasts(FORECAST_MODEL, False, symbol=symbol)
        print(f"{symbol}: {n} forecasts scored from history", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"{symbol}: forecast scoring failed: {exc!r}", flush=True)


@app.get("/symbols")
def symbols() -> dict:
    """The watchlist, including symbols whose history is still downloading.

    Removed symbols are left out. Their rows and their data are still in the database —
    removal only clears the flag — but this endpoint answers "what is on the watchlist",
    and a stock the user took off it is not.
    """
    rows = load_symbols(enabled_only=True, include_failed=True)
    return {"count": len(rows), "symbols": [
        {"symbol": s["symbol"], "name": s["name"], "yahoo": s["yahoo"],
         "status": s["history_status"], "error": s["history_error"],
         "enabled": s["enabled"]}
        for s in rows
    ]}


# Yahoo suffixes we care about, best first. NSE is the project's exchange; BSE is the
# same companies on the other Indian exchange and is worth offering, since a few list
# only there.
_EXCHANGE_RANK = {".NS": 0, ".BO": 1}


def _rank(yahoo: str) -> int:
    for suffix, rank in _EXCHANGE_RANK.items():
        if yahoo.endswith(suffix):
            return rank
    return 9


@app.get("/symbols/search")
def search_symbols(q: str = Query(min_length=2, max_length=60),
                   limit: int = Query(8, ge=1, le=20)) -> dict:
    """Look a company up by name or ticker, so the user does not have to know the symbol.

    Without this, adding a stock meant typing its exact NSE ticker: "TATA POWER" fails
    because the symbol is TATAPOWER, and nothing on screen said so. Yahoo's own search
    resolves the name, and the result carries the exact ticker to add.
    """
    try:
        import yfinance as yf

        quotes = yf.Search(q, max_results=limit * 3).quotes or []
    except Exception as exc:  # noqa: BLE001 - a lookup failure must not 500 the app
        raise HTTPException(503, f"symbol search is unavailable: {exc}") from exc

    # Enabled only. A symbol the user removed is not on the watchlist, and marking it
    # "already added" leaves the app showing it with no Add button — the one state from
    # which a removed stock can never come back. Adding it again re-enables the row it
    # still has, so offering Add here is both correct and cheap.
    known = {s["symbol"] for s in load_symbols(enabled_only=True, include_failed=True)}

    # Keyed by OUR symbol, not Yahoo's. TATAPOWER.NS and TATAPOWER.BO are the same company
    # on two exchanges and would both be stored as TATAPOWER, so offering both as separate
    # choices invites the user to pick one and then be told it already exists.
    best: dict[str, dict] = {}
    for quote in quotes:
        yahoo = (quote.get("symbol") or "").strip()
        # Equities only: the same query also returns indices, futures and currencies,
        # none of which this pipeline can ingest.
        if not yahoo or quote.get("quoteType") != "EQUITY":
            continue
        base = yahoo.rsplit(".", 1)[0] if "." in yahoo else yahoo
        candidate = {
            "symbol": base,
            "yahoo": yahoo,
            "name": quote.get("shortname") or quote.get("longname") or base,
            "exchange": quote.get("exchange"),
            "already_added": base in known,
        }
        current = best.get(base)
        if current is None or _rank(yahoo) < _rank(current["yahoo"]):
            best[base] = candidate

    results = sorted(best.values(), key=lambda r: (_rank(r["yahoo"]), r["symbol"]))
    return {"query": q, "count": len(results[:limit]), "results": results[:limit]}


@app.post("/symbols", status_code=201)
def create_symbol(body: NewSymbol, background: BackgroundTasks) -> dict:
    """Add a stock to the watchlist and start fetching its history.

    The row is created immediately as `pending` and the download runs afterwards, because
    Yahoo can take several seconds and a request that blocks on it looks broken. The
    client polls /symbols to see it turn `ready` or `failed`.
    """
    sym = body.symbol.upper()
    known = {s["symbol"]: s for s in load_symbols(enabled_only=False,
                                                  include_failed=True)}
    held = known.get(sym)
    if held is not None and held["enabled"]:
        raise HTTPException(409, f"{sym} is already on the watchlist")
    if held is not None:
        # Previously removed. The row and everything it has produced are still here, so
        # this is a re-enable, not an insert — and no history needs downloading again
        # unless the earlier attempt never finished.
        row = set_enabled(sym, True)
        if row is None:
            raise HTTPException(404, f"{sym} is not on the watchlist")
        # A ticker that disagrees with the stored one means the row was created before
        # the caller knew better — most often a non-NSE listing saved as ".NS". Take the
        # new one and fetch again, so adding from search repairs a broken row instead of
        # silently restoring it still broken.
        if body.yahoo and body.yahoo != row["yahoo"]:
            row = retarget_symbol(sym, body.yahoo, body.name) or row
        if row["history_status"] != "ready":
            background.add_task(_download_history, sym, row["yahoo"], row["name"])
        return {"symbol": sym, "name": row["name"], "yahoo": row["yahoo"],
                "status": row["history_status"], "note": "Restored to the watchlist."}

    # Default to NSE only when the caller gave nothing. The search returns listings from
    # other exchanges too, and forcing .NS onto one of those invents a ticker that does
    # not exist — AIRTAC is 1590.TW in Taipei, and "1590.NS" downloads nothing and sits
    # in the watchlist as a permanent error row.
    yahoo = body.yahoo or f"{sym}.NS"
    name = body.name or sym
    # Derive aliases a headline might really contain. Defaulting to the provider's name
    # looks right and is not: Yahoo returns it in capitals, which the matcher reads as an
    # acronym and compares case-sensitively as one phrase, so the symbol silently collects
    # no news at all. See derive_aliases.
    aliases = body.aliases or derive_aliases(name, sym)

    row = add_symbol(sym, yahoo, name, aliases, body.exclude)
    if row is None:
        raise HTTPException(409, f"{sym} is already on the watchlist")

    background.add_task(_download_history, sym, yahoo, name)
    return {"symbol": sym, "name": name, "yahoo": yahoo, "status": "pending",
            "note": "History is downloading. Poll /symbols for status."}


@app.delete("/symbols/{symbol}")
def remove_symbol(symbol: str) -> dict:
    """Take a stock off the watchlist.

    It stops being replayed, stops collecting headlines and leaves the app's lists, but
    its bars, alerts and headlines stay in the database — see `set_enabled` for why
    throwing them away would quietly damage the evaluation. Adding the symbol again
    restores it with its history intact.
    """
    sym = symbol.upper()
    row = set_enabled(sym, False)
    if row is None:
        raise HTTPException(404, f"{sym} is not on the watchlist")
    return {"symbol": sym, "enabled": row["enabled"],
            "note": "Removed from the watchlist. Its history is kept."}


@app.get("/prices/latest")
def latest(
    window_minutes: int = Query(DEFAULT_WINDOW, ge=1),
    spark: int = Query(0, ge=0, le=60,
                       description="closes per symbol for a sparkline; 0 omits them"),
) -> dict:
    """The most recent bar for every symbol — what the app's list screen renders."""
    with _cursor() as cur:
        cur.execute(LATEST, (window_minutes,))
        rows = _rows(cur)
        sparks: dict[str, list[float]] = {}
        if spark:
            cur.execute(SPARKS, {"window": window_minutes, "points": spark})
            for r in _rows(cur):
                sparks.setdefault(r["symbol"], []).append(r["close"])
    for r in rows:
        r["change_pct"] = _change_pct(r["close"], r.pop("prev_close"))
        if spark:
            r["spark"] = sparks.get(r["symbol"], [])
    return {"window_minutes": window_minutes, "count": len(rows), "bars": rows}


# Keyset, not OFFSET. Alerts arrive continuously, so an offset-based page 2 skips or
# repeats rows whenever something lands between requests. Comparing the (ts, id) tuple
# against the last row of the previous page is stable no matter what arrives in between.
ALERTS = """
SELECT id, symbol, ts, score, severity, reason, features, created_at
FROM alerts
WHERE {on_watchlist}
  AND (%(symbol)s IS NULL OR symbol = %(symbol)s)
  AND (%(severity)s IS NULL OR severity = %(severity)s)
  AND (%(cursor_ts)s IS NULL OR (ts, id) < (%(cursor_ts)s, %(cursor_id)s))
ORDER BY ts DESC, id DESC
LIMIT %(limit)s
""".format(on_watchlist=ON_WATCHLIST)

ALERTS_TOTAL = """
SELECT count(*) AS total FROM alerts
WHERE {on_watchlist}
  AND (%(symbol)s IS NULL OR symbol = %(symbol)s)
  AND (%(severity)s IS NULL OR severity = %(severity)s)
""".format(on_watchlist=ON_WATCHLIST)

# coalesce in the cursor comparison because published_at is nullable, and a NULL on
# either side of a tuple comparison makes the whole predicate NULL — which would silently
# return nothing rather than the next page.
NEWS = """
SELECT id, symbol, title, source, url, published_at, sentiment_label, sentiment_score,
       relevant
FROM news
WHERE {on_watchlist}
  AND (%(symbol)s IS NULL OR symbol = %(symbol)s)
  AND (NOT %(scored_only)s OR sentiment_label IS NOT NULL)
  AND (NOT %(relevant_only)s OR relevant)
  AND (%(label)s IS NULL OR sentiment_label = %(label)s)
  AND (%(cursor_ts)s IS NULL
       OR (coalesce(published_at, 'epoch'::timestamptz), id)
          < (coalesce(%(cursor_ts)s::timestamptz, 'epoch'::timestamptz), %(cursor_id)s))
ORDER BY coalesce(published_at, 'epoch'::timestamptz) DESC, id DESC
LIMIT %(limit)s
""".format(on_watchlist=ON_WATCHLIST)

NEWS_TOTAL = """
SELECT count(*) AS total FROM news
WHERE {on_watchlist}
  AND (%(symbol)s IS NULL OR symbol = %(symbol)s)
  AND (NOT %(scored_only)s OR sentiment_label IS NOT NULL)
  AND (NOT %(relevant_only)s OR relevant)
  AND (%(label)s IS NULL OR sentiment_label = %(label)s)
""".format(on_watchlist=ON_WATCHLIST)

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
  AND n.{on_watchlist}
GROUP BY n.symbol
ORDER BY n.symbol
""".format(on_watchlist=ON_WATCHLIST)


@app.get("/alerts")
def alerts(
    symbol: str | None = None,
    severity: str | None = Query(None, pattern="^(HIGH|MEDIUM|LOW)$"),
    limit: int = Query(50, ge=1, le=500),
    cursor_ts: str | None = Query(None, description="`ts` of the last row you have"),
    cursor_id: int | None = Query(None, description="`id` of the last row you have"),
) -> dict:
    """Anomaly alerts, newest first.

    `total` is how many match the filter, not how many are returned — a list that shows
    60 of 2,522 should not report 60 as the count.
    """
    params = {"symbol": symbol.upper() if symbol else None, "severity": severity,
              "limit": limit, "cursor_ts": cursor_ts, "cursor_id": cursor_id}
    with _cursor() as cur:
        cur.execute(ALERTS, params)
        rows = _rows(cur)
        cur.execute(ALERTS_TOTAL, params)
        total = _rows(cur)[0]["total"]
    nxt = ({"ts": rows[-1]["ts"], "id": rows[-1]["id"]}
           if len(rows) == limit else None)
    return {"count": len(rows), "total": total, "next": nxt, "alerts": rows}


@app.get("/news")
def news(
    symbol: str | None = None,
    label: str | None = Query(None, pattern="^(positive|negative|neutral)$"),
    scored_only: bool = True,
    relevant_only: bool = True,
    limit: int = Query(50, ge=1, le=500),
    cursor_ts: str | None = Query(None, description="`published_at` of your last row"),
    cursor_id: int | None = Query(None, description="`id` of your last row"),
) -> dict:
    """Headlines with FinBERT sentiment. `sentiment_score` is signed polarity, [-1, 1].

    Off-topic rows are hidden by default. `relevant_only=false` returns them too, which is
    what the relevance measurement in the report is drawn from.
    """
    params = {"symbol": symbol.upper() if symbol else None, "label": label,
              "scored_only": scored_only, "relevant_only": relevant_only, "limit": limit,
              "cursor_ts": cursor_ts, "cursor_id": cursor_id}
    with _cursor() as cur:
        cur.execute(NEWS, params)
        rows = _rows(cur)
        cur.execute(NEWS_TOTAL, params)
        total = _rows(cur)[0]["total"]
    nxt = ({"ts": rows[-1]["published_at"], "id": rows[-1]["id"]}
           if len(rows) == limit else None)
    return {"count": len(rows), "total": total, "next": nxt, "news": rows}


# Per-symbol alert counts, so the price list can show which symbols are misbehaving
# without the client having to hold every alert row to count them itself.
# Today's alerts only, by the IST trading date.
#
# This counted every alert ever recorded, which read as a lifetime tally: after seven
# weeks each symbol carried 120-270 alerts and had seen at least one HIGH, so every badge
# in the list was red and none of them distinguished anything. The badge exists to say
# which symbol is worth opening now, and a running total cannot answer that. Scoped to
# today it does: a handful go red on a day when something actually happened, and on a
# quiet day the badge is absent, which is the honest answer rather than a stale one.
#
# The symbol detail screen still lists the full history; only this triage count is scoped.
ALERT_SUMMARY = """
SELECT symbol,
       count(*)                                     AS total,
       count(*) FILTER (WHERE severity = 'HIGH')    AS high,
       count(*) FILTER (WHERE severity = 'MEDIUM')  AS medium,
       count(*) FILTER (WHERE severity = 'LOW')     AS low,
       max(ts)                                      AS latest_ts
FROM alerts
WHERE {on_watchlist}
  AND (ts AT TIME ZONE 'Asia/Kolkata')::date
      = (now() AT TIME ZONE 'Asia/Kolkata')::date
GROUP BY symbol
ORDER BY symbol
""".format(on_watchlist=ON_WATCHLIST)


@app.get("/alerts/summary")
def alert_summary() -> dict:
    """How many alerts each symbol has raised today, by severity.

    Today's, not all time — see ALERT_SUMMARY for why. The app draws no badge when a
    symbol has none, so a quiet day shows a clean list.
    """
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


LATEST_FORECASTS = """
SELECT symbol, ts, horizon_min, direction, prob_up, model_version FROM (
    SELECT symbol, ts, horizon_min, direction, prob_up, model_version,
           row_number() OVER (PARTITION BY symbol ORDER BY ts DESC) AS rn
    FROM forecasts
    WHERE {on_watchlist}
) t WHERE rn = 1
ORDER BY symbol
""".format(on_watchlist=ON_WATCHLIST)

FORECASTS = """
SELECT symbol, ts, horizon_min, direction, prob_up, model_version
FROM forecasts
WHERE {on_watchlist}
  AND (%(symbol)s IS NULL OR symbol = %(symbol)s)
ORDER BY ts DESC
LIMIT %(limit)s
""".format(on_watchlist=ON_WATCHLIST)

# How the two signals combine into one label.
#
# Nominally equal weights, but the forecast's contribution is small by construction:
# prob_up sits near 0.5, so its tilt rarely exceeds +/-0.3, while sentiment polarity uses
# the full [-1, 1]. Sentiment therefore dominates in practice, which is the right balance
# given the forecast is not statistically better than always predicting DOWN (PROJECT.md).
# The components are returned alongside the label so a reader can see which one moved it
# rather than taking the verdict on trust.
FORECAST_WEIGHT = 0.5
SENTIMENT_WEIGHT = 0.5
OUTLOOK_BAND = 0.15


def _outlook_label(score: float) -> str:
    if score >= OUTLOOK_BAND:
        return "Bullish"
    if score <= -OUTLOOK_BAND:
        return "Bearish"
    return "Neutral"


@app.get("/forecasts")
def forecasts(
    symbol: str | None = None,
    limit: int = Query(50, ge=1, le=500),
) -> dict:
    """Direction forecasts, newest first."""
    with _cursor() as cur:
        cur.execute(FORECASTS, {"symbol": symbol.upper() if symbol else None,
                                "limit": limit})
        rows = _rows(cur)
    return {"count": len(rows), "model": _model_meta(), "forecasts": rows}


@app.get("/outlook")
def outlook() -> dict:
    """Bullish / Neutral / Bearish per symbol, from the forecast and news sentiment.

    Educational only, and labelled as such: SEBI rules make Buy/Sell language a regulated
    activity, and the underlying forecast is barely better than chance in any case.
    """
    with _cursor() as cur:
        cur.execute(LATEST_FORECASTS)
        latest = {r["symbol"]: r for r in _rows(cur)}
        cur.execute(SENTIMENT_SUMMARY)
        sentiment = {r["symbol"]: r for r in _rows(cur)}

    out = []
    for stock in load_symbols():
        sym = stock["symbol"]
        f, s = latest.get(sym), sentiment.get(sym)
        forecast_tilt = (float(f["prob_up"]) - 0.5) * 2 if f else 0.0
        sentiment_tilt = float(s["avg_polarity"]) if s else 0.0
        score = FORECAST_WEIGHT * forecast_tilt + SENTIMENT_WEIGHT * sentiment_tilt
        out.append({
            "symbol": sym,
            "name": stock["name"],
            "label": _outlook_label(score),
            "score": round(score, 4),
            "forecast": None if not f else {
                "direction": f["direction"], "prob_up": round(float(f["prob_up"]), 4),
                "ts": f["ts"], "horizon_min": f["horizon_min"],
            },
            "sentiment": None if not s else {
                "avg_polarity": round(float(s["avg_polarity"]), 4),
                "headlines": s["headlines"],
            },
        })
    return {
        "count": len(out),
        "model": _model_meta(),
        "disclaimer": "Educational project. Not investment advice.",
        "outlook": out,
    }


LATEST_BAR = """
SELECT symbol, ts, close, sma_20,
       (SELECT close FROM price_bars p2
        WHERE p2.symbol = p.symbol AND p2.window_minutes = p.window_minutes
          AND p2.ts < p.ts ORDER BY p2.ts DESC LIMIT 1) AS prev_close
FROM price_bars p
WHERE symbol = %(symbol)s AND window_minutes = %(window)s
ORDER BY ts DESC LIMIT 1
"""

ONE_FORECAST = """
SELECT symbol, ts, horizon_min, direction, prob_up
FROM forecasts WHERE symbol = %(symbol)s ORDER BY ts DESC LIMIT 1
"""

ONE_ALERT_COUNTS = """
SELECT count(*) AS total,
       count(*) FILTER (WHERE severity = 'HIGH')   AS high,
       count(*) FILTER (WHERE severity = 'MEDIUM') AS medium,
       count(*) FILTER (WHERE severity = 'LOW')    AS low
FROM alerts WHERE symbol = %(symbol)s
"""

ONE_SENTIMENT = """
SELECT symbol, count(*) AS headlines, avg(sentiment_score) AS avg_polarity
FROM news WHERE symbol = %(symbol)s AND sentiment_label IS NOT NULL AND relevant
GROUP BY symbol
"""


COMPARE_SERIES = """
SELECT symbol, ts, close FROM (
    SELECT symbol, ts, close,
           row_number() OVER (PARTITION BY symbol ORDER BY ts DESC) AS rn
    FROM price_bars
    WHERE window_minutes = %(window)s AND symbol = ANY(%(symbols)s)
) t WHERE rn <= %(limit)s
ORDER BY symbol, ts
"""

MAX_COMPARE = 4


@app.get("/compare")
def compare(
    symbols: str,
    limit: int = Query(120, ge=10, le=500),
    window_minutes: int = Query(DEFAULT_WINDOW, ge=1),
) -> dict:
    """Two to four symbols side by side, with the series each one needs for a chart.

    Closes are returned raw, not rebased. Comparing them needs each series normalised to a
    common start, but that is a property of the chart rather than of the data, and the
    numbers shown beside it (last price, change) are the real ones. The client rebases.
    """
    wanted = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not 2 <= len(wanted) <= MAX_COMPARE:
        raise HTTPException(
            400, f"choose between 2 and {MAX_COMPARE} symbols, got {len(wanted)}")
    if len(set(wanted)) != len(wanted):
        raise HTTPException(400, "symbols must be distinct")

    known = {s["symbol"]: s["name"] for s in load_symbols()}
    unknown = [s for s in wanted if s not in known]
    if unknown:
        raise HTTPException(404, f"not in the watchlist: {', '.join(unknown)}")

    with _cursor() as cur:
        cur.execute(COMPARE_SERIES,
                    {"symbols": wanted, "limit": limit, "window": window_minutes})
        series: dict[str, list] = {s: [] for s in wanted}
        for row in _rows(cur):
            series[row["symbol"]].append({"ts": row["ts"], "close": row["close"]})

        cur.execute(ALERT_SUMMARY)
        alert_counts = {r["symbol"]: r for r in _rows(cur)}
        cur.execute(SENTIMENT_SUMMARY)
        sentiment = {r["symbol"]: r for r in _rows(cur)}
        cur.execute(LATEST_FORECASTS)
        forecasts = {r["symbol"]: r for r in _rows(cur)}

    labels = {o["symbol"]: o["label"] for o in outlook()["outlook"]}

    out = []
    for sym in wanted:
        points = series[sym]
        change = None
        if len(points) >= 2:
            change = _change_pct(points[-1]["close"], points[-2]["close"])
        window_change = None
        if len(points) >= 2 and points[0]["close"]:
            window_change = round(
                (points[-1]["close"] - points[0]["close"]) / points[0]["close"] * 100, 3)
        counts = alert_counts.get(sym, {})
        sent = sentiment.get(sym)
        fc = forecasts.get(sym)
        out.append({
            "symbol": sym,
            "name": known[sym],
            "close": points[-1]["close"] if points else None,
            "change_pct": change,
            # Move across the plotted window, which is what the chart actually shows and
            # the only figure that compares fairly between a Rs 262 stock and a Rs 11,000 one.
            "window_change_pct": window_change,
            "alerts": {"total": counts.get("total", 0), "high": counts.get("high", 0)},
            "sentiment": None if not sent else {
                "avg_polarity": round(float(sent["avg_polarity"]), 4),
                "headlines": sent["headlines"],
            },
            "forecast": None if not fc else {
                "direction": fc["direction"], "prob_up": round(float(fc["prob_up"]), 4),
            },
            "outlook": labels.get(sym),
            "series": points,
        })
    return {"count": len(out), "window_minutes": window_minutes, "compare": out}


@app.get("/summary/{symbol}")
def summary(symbol: str, window_minutes: int = Query(DEFAULT_WINDOW, ge=1)) -> dict:
    """One symbol explained in plain English, assembled from its own rows.

    Deliberately not generated by a language model: every sentence has to trace back to a
    row, which is what makes it defensible. See api/summarize.py.
    """
    sym = symbol.upper()
    with _cursor() as cur:
        cur.execute(LATEST_BAR, {"symbol": sym, "window": window_minutes})
        bars = _rows(cur)
        bar = bars[0] if bars else None
        if bar:
            bar["change_pct"] = _change_pct(bar["close"], bar.pop("prev_close"))

        # cursor_* are part of these queries now; the summary wants the first page, so
        # they are explicitly None rather than absent.
        cur.execute(ALERTS, {"symbol": sym, "severity": None, "limit": 20,
                             "cursor_ts": None, "cursor_id": None})
        alerts = _rows(cur)

        cur.execute(ONE_ALERT_COUNTS, {"symbol": sym})
        alert_counts = _rows(cur)[0]

        cur.execute(NEWS, {"symbol": sym, "label": None, "scored_only": True,
                           "relevant_only": True, "limit": 20,
                           "cursor_ts": None, "cursor_id": None})
        news = _rows(cur)

        cur.execute(ONE_SENTIMENT, {"symbol": sym})
        sent_rows = _rows(cur)
        sentiment = sent_rows[0] if sent_rows else None

        cur.execute(ONE_FORECAST, {"symbol": sym})
        f_rows = _rows(cur)
        forecast = f_rows[0] if f_rows else None

    if bar is None and not alerts and not news:
        raise HTTPException(404, f"nothing known about {sym}")

    meta = _model_meta()
    picked = next((o for o in outlook()["outlook"] if o["symbol"] == sym), None)
    return build_summary(sym, bar, alerts, news, sentiment, forecast, picked,
                         meta.get("accuracy_pct"), alert_counts)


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
