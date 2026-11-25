"""Fetch headlines from Google News RSS (per company) and market-wide RSS feeds.

Every headline is checked against the queried company's aliases before it is stored.
Google News answers a quoted company-name query with "related coverage" too, so trusting
the query alone filed unrelated stories under a symbol — "USD / INR Exchange Rate Today"
arrived under both RELIANCE and TCS. Measured over the first 491 rows, only 56% of stored
headlines named the company they were filed under, which makes a per-symbol sentiment
average partly noise. See common/newsmatch.py for the rules.

New headlines are inserted into Postgres `news` (sentiment empty, FinBERT fills it later)
and published to Kafka topic `news`. Duplicates are skipped via a unique (symbol, url_hash).
    python -m ingestion.news_fetcher --once
    python -m ingestion.news_fetcher --every-minutes 15
    python -m ingestion.news_fetcher --once --dry-run
    python -m ingestion.news_fetcher --audit                # re-check stored rows
    python -m ingestion.news_fetcher --audit --reclassify   # ...and update the flag
"""
import argparse
import hashlib
import time
from datetime import datetime, timezone
from urllib.parse import quote_plus

import feedparser

from common.config import KAFKA_BOOTSTRAP, NEWS_TOPIC, PG_DSN, load_general_feeds
from common.symbols import load_symbols, seed_from_yaml
from common.kafka_io import JsonProducer
from common.newsmatch import SymbolMatcher

USER_AGENT = "Mozilla/5.0 (stock-intel M.Tech project)"


def google_news_url(company: str) -> str:
    q = quote_plus(f'"{company}" when:1d')
    return f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"


def parse_entry(entry, feed_title: str) -> dict | None:
    title = (entry.get("title") or "").strip()
    link = entry.get("link")
    if not title or not link:
        return None
    published = None
    if entry.get("published_parsed"):
        published = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
    source = (entry.get("source") or {}).get("title") or feed_title
    return {"title": title, "url": link, "source": source, "published_at": published,
            "url_hash": hashlib.sha1(link.encode()).hexdigest()}


def collect(stocks, matcher: SymbolMatcher, title_filter: bool = True) -> list[dict]:
    items = []
    dropped = 0
    # 1) per-company Google News queries. The query named the company, but the results
    #    do not all mention it, so each one is still checked.
    for s in stocks:
        feed = feedparser.parse(google_news_url(s["name"]), agent=USER_AGENT)
        for e in feed.entries:
            item = parse_entry(e, feed.feed.get("title", "Google News"))
            if not item:
                continue
            if title_filter and not matcher.matches(s["symbol"], item["title"]):
                dropped += 1
                continue
            items.append({**item, "symbol": s["symbol"]})
    # 2) market-wide feeds, matched to symbols by alias. One story can name several.
    for url in load_general_feeds():
        feed = feedparser.parse(url, agent=USER_AGENT)
        if feed.bozo and not feed.entries:
            print(f"warning: could not read {url}")
            continue
        for e in feed.entries:
            item = parse_entry(e, feed.feed.get("title", url))
            if not item:
                continue
            for sym in matcher.symbols_for(item["title"]):
                items.append({**item, "symbol": sym})
    if dropped:
        print(f"  dropped {dropped} Google results that never named the company")
    return items


def store_and_publish(items, producer: JsonProducer, conn) -> int:
    new = 0
    with conn.cursor() as cur:
        for it in items:
            cur.execute(
                """INSERT INTO news (symbol, title, source, url, url_hash, published_at,
                                      relevant)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (symbol, url_hash) DO NOTHING RETURNING id""",
                (it["symbol"], it["title"], it["source"], it["url"], it["url_hash"],
                 it["published_at"], it.get("relevant", True)),
            )
            row = cur.fetchone()
            if row:
                new += 1
                producer.send(NEWS_TOPIC, it["symbol"], {**it, "id": row[0],
                              "fetched_at_ms": int(time.time() * 1000)})
    conn.commit()
    producer.flush()
    return new


def run_once(stocks, matcher, producer, conn, dry_run: bool, title_filter: bool = True):
    items = collect(stocks, matcher, title_filter)
    if dry_run:
        for it in items[:40]:
            print(f"{it['symbol']:<11} {it['published_at']}  {it['title'][:100]}")
        print(f"(dry run) collected {len(items)} headline-symbol pairs")
        return
    new = store_and_publish(items, producer, conn)
    print(f"{datetime.now():%H:%M:%S} collected {len(items)}, new {new}")


AUDIT_ROWS = "SELECT symbol, title, id FROM news ORDER BY symbol, id"


def audit(matcher: SymbolMatcher, write: bool = False) -> None:
    """Re-check stored rows against the current rules and report.

    With `write`, updates the `relevant` flag instead of deleting anything. Rows are kept
    deliberately: Google News is queried with when:1d, so a deleted headline can never be
    re-fetched, and the off-topic rows are the evidence behind the relevance measurement
    quoted in PROJECT.md. Analysis and the API read only `relevant` rows, which gets the
    clean averages that deleting would have got, reversibly.

    Kept as a command rather than ad-hoc SQL because the aliases will change again, and the
    next person needs the same answer to be reproducible.
    """
    import psycopg2

    with psycopg2.connect(PG_DSN) as conn, conn.cursor() as cur:
        cur.execute(AUDIT_ROWS)
        rows = cur.fetchall()
    if not rows:
        print("news table is empty.")
        return

    per: dict[str, list[int]] = {}
    rejects = []
    for symbol, title, _ in rows:
        ok = matcher.matches(symbol, title)
        counts = per.setdefault(symbol, [0, 0])
        counts[0 if ok else 1] += 1
        if not ok:
            rejects.append((symbol, title))

    kept = sum(c[0] for c in per.values())
    off_topic = [r[2] for r in rows if not matcher.matches(r[0], r[1])]
    on_topic = [r[2] for r in rows if matcher.matches(r[0], r[1])]
    print(f"{kept}/{len(rows)} stored headlines name the symbol they are filed under "
          f"({kept / len(rows) * 100:.0f}%)")
    print(f"{len(rejects)} are off topic\n")
    print(f"{'symbol':<11} {'keep':>5} {'drop':>5}  off-topic")
    for symbol, (ok, bad) in sorted(per.items(), key=lambda kv: -kv[1][1]):
        print(f"{symbol:<11} {ok:>5} {bad:>5}  {bad / (ok + bad) * 100:5.0f}%")
    print("\nsample of off-topic rows:")
    for symbol, title in rejects[:10]:
        print(f"  {symbol:<11} {title[:84]}")
    if not write:
        print("\nRead-only. Pass --reclassify to update the `relevant` flag.")
        return
    with psycopg2.connect(PG_DSN) as conn, conn.cursor() as cur:
        cur.execute("UPDATE news SET relevant = FALSE WHERE id = ANY(%s)", (off_topic,))
        cleared = cur.rowcount
        cur.execute("UPDATE news SET relevant = TRUE WHERE id = ANY(%s)", (on_topic,))
        restored = cur.rowcount
        conn.commit()
    print(f"\nFlagged {cleared} rows irrelevant, {restored} relevant. Nothing deleted.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--every-minutes", type=float, default=15)
    ap.add_argument("--dry-run", action="store_true", help="print headlines; no Postgres or Kafka")
    ap.add_argument("--audit", action="store_true",
                    help="re-check stored rows against the current aliases; writes nothing")
    ap.add_argument("--reclassify", action="store_true",
                    help="with --audit: update the `relevant` flag on stored rows. "
                         "Rows are never deleted — see audit() for why")
    ap.add_argument("--no-title-filter", action="store_true",
                    help="keep every Google result, as before the filter existed")
    args = ap.parse_args()

    seed_from_yaml()
    # No ready_only: headlines need no price history, so a newly added symbol starts
    # collecting news straight away.
    stocks = load_symbols()
    matcher = SymbolMatcher(stocks)

    if args.audit:
        audit(matcher, write=args.reclassify)
        return

    producer = JsonProducer(KAFKA_BOOTSTRAP, dry_run=True) if args.dry_run else JsonProducer(KAFKA_BOOTSTRAP)
    conn = None
    if not args.dry_run:
        import psycopg2
        conn = psycopg2.connect(PG_DSN)
    try:
        while True:
            # Re-read the watchlist every cycle. Loading it once meant a stock added from
            # the app after this job started was never queried — the comment above claimed
            # it would start collecting straight away, and only startup honoured that.
            if not args.once:
                stocks = load_symbols()
                matcher = SymbolMatcher(stocks)
            run_once(stocks, matcher, producer, conn, args.dry_run,
                     title_filter=not args.no_title_filter)
            if args.once:
                break
            time.sleep(args.every_minutes * 60)
    finally:
        if conn:
            conn.close()


if __name__ == "__main__":
    main()
