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


# Legal-form tails that never appear in a headline. Stripped longest-first, so
# "INDIA LIMITED" goes before "LIMITED".
_LEGAL_TAILS = (
    "INDIA LIMITED", "INDIA LTD", "LIMITED", "LTD.", "LTD", "CORPORATION", "CORP.",
    "CORP", "COMPANY", "CO.", "PLC", "INC.", "INC",
)


def derive_aliases(name: str, symbol: str) -> list[str]:
    """Aliases a headline might actually contain, from a provider's legal name.

    Yahoo returns the registered name in capitals — "EICHER MOTORS LTD". Handing that
    straight to the matcher fails twice over: `isupper()` is True for it, so it is matched
    case-sensitively, and it is matched as one exact phrase. No headline ever writes
    "EICHER MOTORS LTD", so a symbol added from the app collected no news at all, silently.
    The seeded symbols never showed this because `config/watchlist.yaml` gives them
    hand-written aliases like [Reliance Industries, RIL, Reliance, Jio].

    So strip the legal tail and restore ordinary capitalisation, which also takes the alias
    out of the case-sensitive branch: "Eicher Motors" matches "Eicher Motors shares rise".
    A short all-caps name with no tail is left alone — "ITC" is a real acronym, and
    case-sensitivity is exactly what stops it matching "itc" inside another word.
    """
    aliases: list[str] = []
    cleaned = " ".join((name or "").split())
    if not cleaned:
        return [symbol]

    upper = cleaned.upper()
    for tail in _LEGAL_TAILS:
        if upper.endswith(" " + tail):
            cleaned = cleaned[: len(cleaned) - len(tail) - 1].rstrip()
            break

    # A single short token is an acronym, not a name shouted in capitals.
    if cleaned.isupper() and not (len(cleaned.split()) == 1 and len(cleaned) <= 5):
        cleaned = cleaned.title()

    if cleaned:
        aliases.append(cleaned)
    # Keep the full legal name too: harmless, and it catches the formal filing headline.
    full = " ".join((name or "").split())
    if full and full not in aliases:
        aliases.append(full)
    return aliases or [symbol]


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


def set_enabled(symbol: str, enabled: bool, dsn: str = PG_DSN) -> dict | None:
    """Turn a symbol on or off. Returns the updated row, or None if it is not known.

    Removing a symbol from the watchlist disables it rather than deleting the row, and
    nothing it has already produced is touched. Three reasons, in order of how much they
    would hurt:

    - `price_bars` is the training set. Deleting a symbol's bars would silently shrink the
      data the LSTM was fitted on and the evaluation quotes, and nothing would flag it.
    - Its alerts and headlines are evidence for the report. An alert that cannot be traced
      back to a symbol on the watchlist is worse than useless.
    - Re-adding would mean downloading sixty days of history again for data already held.

    Every read path already honours the flag — `load_symbols` filters on it by default —
    so a disabled symbol stops being replayed, stops collecting headlines and leaves the
    app's lists, which is what "removed" has to mean from the outside.
    """
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE symbols SET enabled = %s
               WHERE symbol = %s
               RETURNING symbol, yahoo, name, aliases, exclude, enabled, history_status,
                         history_error, history_at, added_at""",
            (enabled, symbol),
        )
        rows = _row(cur)
        conn.commit()
    return rows[0] if rows else None


def retarget_symbol(symbol: str, yahoo: str, name: str | None = None,
                    dsn: str = PG_DSN) -> dict | None:
    """Point a symbol at a different Yahoo ticker and mark its history for re-download.

    The repair path for a row whose ticker was wrong. Adding a stock from search used to
    assume every listing was on the NSE, so a result from another exchange was stored
    with a ".NS" ticker that downloads nothing — and because the row existed, adding it
    again changed nothing and the error row stayed for good. Re-adding now carries the
    ticker from the search result, and this applies it.
    """
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE symbols
               SET yahoo = %s,
                   name = coalesce(%s, name),
                   history_status = 'pending',
                   history_error = NULL
               WHERE symbol = %s
               RETURNING symbol, yahoo, name, aliases, exclude, enabled, history_status,
                         history_error, history_at, added_at""",
            (yahoo, name, symbol),
        )
        rows = _row(cur)
        conn.commit()
    return rows[0] if rows else None
