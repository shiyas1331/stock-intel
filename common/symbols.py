"""The watchlist, stored in Postgres so symbols can be added while the system runs.

`config/watchlist.yaml` is still in the repository, but as a **seed** rather than the
source of truth: `seed_from_yaml` inserts anything missing on first use, so a fresh
database comes up with the original fifteen and nothing has to be typed back in.

Two states matter to callers. A symbol added at runtime has no Parquet history until the
download finishes, so the producer asks for `ready_only=True` and replays only what it can
actually read. The news fetcher takes every enabled symbol immediately, because headlines
need no price history. Getting that backwards produces a confusing "no history for X"
warning on every replay loop instead of a symbol that quietly starts working.
"""
import psycopg2
from psycopg2.extras import execute_values

from common.config import PG_DSN, load_watchlist

SELECT = """
SELECT symbol, yahoo, name, aliases, exclude, enabled, history_status, history_error,
       history_at, added_at
FROM symbols
WHERE (NOT %(enabled_only)s OR enabled)
  AND (NOT %(ready_only)s OR history_status = 'ready')
  AND (%(include_failed)s OR history_status <> 'failed')
ORDER BY symbol
"""

INSERT = """
INSERT INTO symbols (symbol, yahoo, name, aliases, exclude, history_status)
VALUES %s
ON CONFLICT (symbol) DO NOTHING
"""


def _row(cur) -> list[dict]:
    cols = [c.name for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def seed_from_yaml(dsn: str = PG_DSN) -> int:
    """Insert any YAML symbol not already present. Returns how many were added."""
    stocks = load_watchlist()
    rows = [
        (s["symbol"], s["yahoo"], s["name"], s.get("aliases") or [],
         s.get("exclude") or [], "ready")  # the seed fifteen already have history on disk
        for s in stocks
    ]
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        before = cur.rowcount
        execute_values(cur, INSERT, rows)
        added = cur.rowcount
        conn.commit()
    return max(added, 0) if added != before else 0


def load_symbols(ready_only: bool = False, enabled_only: bool = True,
                 include_failed: bool = False, dsn: str = PG_DSN) -> list[dict]:
    """Watchlist rows, shaped like the YAML entries so existing callers are unchanged.

    `failed` symbols are left out by default. A pending symbol deserves optimism — its
    download may still be running — but a failed one is usually a ticker that does not
    exist, and leaving it in means the news fetcher spends a Google query on it every
    fifteen minutes forever. The API passes `include_failed=True` so the client can still
    show the failure and let someone remove it.
    """
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(SELECT, {"ready_only": ready_only, "enabled_only": enabled_only,
                             "include_failed": include_failed})
        return _row(cur)


def add_symbol(symbol: str, yahoo: str, name: str, aliases: list[str] | None = None,
               exclude: list[str] | None = None, dsn: str = PG_DSN) -> dict | None:
    """Insert one symbol as `pending`. Returns the row, or None if it already existed."""
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO symbols (symbol, yahoo, name, aliases, exclude, history_status)
               VALUES (%s, %s, %s, %s, %s, 'pending')
               ON CONFLICT (symbol) DO NOTHING
               RETURNING symbol, yahoo, name, aliases, exclude, enabled, history_status,
                         history_error, history_at, added_at""",
            (symbol, yahoo, name, aliases or [symbol], exclude or []),
        )
        rows = _row(cur)
        conn.commit()
    return rows[0] if rows else None


def set_history_status(symbol: str, status: str, error: str | None = None,
                       dsn: str = PG_DSN) -> None:
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE symbols SET history_status = %s, history_error = %s,
                                  history_at = now()
               WHERE symbol = %s""",
            (status, error, symbol),
        )
        conn.commit()
