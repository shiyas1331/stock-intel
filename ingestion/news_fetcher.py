"""Fetch headlines from Google News RSS (per company) and market-wide RSS feeds.

New headlines are inserted into Postgres `news` (sentiment empty, FinBERT fills it later)
and published to Kafka topic `news`. Duplicates are skipped via a unique (symbol, url_hash).
    python -m ingestion.news_fetcher --once
    python -m ingestion.news_fetcher --every-minutes 15
    python -m ingestion.news_fetcher --once --dry-run
"""
import argparse
import hashlib
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote_plus

import feedparser

from common.config import KAFKA_BOOTSTRAP, NEWS_TOPIC, PG_DSN, load_general_feeds, load_watchlist
from common.kafka_io import JsonProducer

USER_AGENT = "Mozilla/5.0 (stock-intel M.Tech project)"


def google_news_url(company: str) -> str:
    q = quote_plus(f'"{company}" when:1d')
    return f"https://news.google.com/rss/search?q={q}&hl=en-IN&gl=IN&ceid=IN:en"


def alias_patterns(stocks):
    return {
        s["symbol"]: re.compile(r"(?<!\w)(" + "|".join(re.escape(a) for a in s["aliases"]) + r")(?!\w)",
                                re.IGNORECASE)
        for s in stocks
    }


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


def collect(stocks) -> list[dict]:
    items = []
    # 1) per-company Google News queries
    for s in stocks:
        feed = feedparser.parse(google_news_url(s["name"]), agent=USER_AGENT)
        for e in feed.entries:
            item = parse_entry(e, feed.feed.get("title", "Google News"))
            if item:
                items.append({**item, "symbol": s["symbol"]})
    # 2) market-wide feeds, matched to symbols by alias
    patterns = alias_patterns(stocks)
    for url in load_general_feeds():
        feed = feedparser.parse(url, agent=USER_AGENT)
        if feed.bozo and not feed.entries:
            print(f"warning: could not read {url}")
            continue
        for e in feed.entries:
            item = parse_entry(e, feed.feed.get("title", url))
            if not item:
                continue
            for sym, pat in patterns.items():
                if pat.search(item["title"]):
                    items.append({**item, "symbol": sym})
    return items


def store_and_publish(items, producer: JsonProducer, conn) -> int:
    new = 0
    with conn.cursor() as cur:
        for it in items:
            cur.execute(
                """INSERT INTO news (symbol, title, source, url, url_hash, published_at)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   ON CONFLICT (symbol, url_hash) DO NOTHING RETURNING id""",
                (it["symbol"], it["title"], it["source"], it["url"], it["url_hash"], it["published_at"]),
            )
            row = cur.fetchone()
            if row:
                new += 1
                producer.send(NEWS_TOPIC, it["symbol"], {**it, "id": row[0],
                              "fetched_at_ms": int(time.time() * 1000)})
    conn.commit()
    producer.flush()
    return new


def run_once(stocks, producer, conn, dry_run: bool):
    items = collect(stocks)
    if dry_run:
        for it in items[:40]:
            print(f"{it['symbol']:<11} {it['published_at']}  {it['title'][:100]}")
        print(f"(dry run) collected {len(items)} headline-symbol pairs")
        return
    new = store_and_publish(items, producer, conn)
    print(f"{datetime.now():%H:%M:%S} collected {len(items)}, new {new}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--every-minutes", type=float, default=15)
    ap.add_argument("--dry-run", action="store_true", help="print headlines; no Postgres or Kafka")
    args = ap.parse_args()

    stocks = load_watchlist()
    producer = JsonProducer(KAFKA_BOOTSTRAP, dry_run=True) if args.dry_run else JsonProducer(KAFKA_BOOTSTRAP)
    conn = None
    if not args.dry_run:
        import psycopg2
        conn = psycopg2.connect(PG_DSN)
    try:
        while True:
            run_once(stocks, producer, conn, args.dry_run)
            if args.once:
                break
            time.sleep(args.every_minutes * 60)
    finally:
        if conn:
            conn.close()


if __name__ == "__main__":
    main()
