"""Day 6: FinBERT sentiment over stored headlines -> `news.sentiment_*`.

    python -m ml.score_sentiment                      # score everything unscored, once
    python -m ml.score_sentiment --loop --interval 300
    python -m ml.score_sentiment --limit 20 --dry-run # print, write nothing

Runs as its own periodic job rather than inside Spark. The news feed produces a few
hundred headlines a day, not a stream, and a 400 MB transformer loaded into every Spark
executor would cost far more than it returns.

`sentiment_score` is a **signed polarity**, p(positive) - p(negative), in [-1, 1] — not the
confidence of the winning label. The evaluation needs sentiment correlated against price
moves, and for that a single signed axis is what is wanted: "0.8 negative" and
"0.8 positive" must not look alike, which is exactly what a confidence score would do.
`sentiment_label` still carries FinBERT's argmax, so nothing is lost.
"""
import argparse
import time

import psycopg2
from psycopg2.extras import execute_values

from common.config import PG_DSN

MODEL = "ProsusAI/finbert"
LABELS = ("positive", "negative", "neutral")

UNSCORED = """
SELECT id, title FROM news
WHERE sentiment_label IS NULL
ORDER BY published_at DESC NULLS LAST, id DESC
LIMIT %s
"""

ALL_ROWS = "SELECT id, title FROM news ORDER BY id LIMIT %s"

WRITE = """
UPDATE news AS n SET
    sentiment_label = v.label,
    sentiment_score = v.score,
    scored_at = now()
FROM (VALUES %s) AS v(id, label, score)
WHERE n.id = v.id
"""


def load_pipeline(device: str):
    """Imported lazily: torch takes seconds to import and the CLI should fail fast."""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(MODEL)
    model = AutoModelForSequenceClassification.from_pretrained(MODEL)
    model.eval()
    model.to(device)
    # FinBERT's own id2label is authoritative; do not assume the column order.
    order = [model.config.id2label[i].lower() for i in range(model.config.num_labels)]
    return torch, tok, model, order


def score_titles(titles: list[str], torch, tok, model, order: list[str],
                 device: str, batch_size: int) -> list[tuple[str, float]]:
    out = []
    for i in range(0, len(titles), batch_size):
        chunk = titles[i:i + batch_size]
        enc = tok(chunk, padding=True, truncation=True, max_length=128,
                  return_tensors="pt").to(device)
        with torch.no_grad():
            probs = torch.softmax(model(**enc).logits, dim=-1).cpu()
        for row in probs:
            p = {order[j]: float(row[j]) for j in range(len(order))}
            label = max(p, key=p.get)
            out.append((label, p.get("positive", 0.0) - p.get("negative", 0.0)))
    return out


def run_once(limit: int, batch_size: int, device: str, rescore: bool,
             dry_run: bool, loaded=None) -> int:
    with psycopg2.connect(PG_DSN) as conn, conn.cursor() as cur:
        cur.execute(ALL_ROWS if rescore else UNSCORED, (limit,))
        rows = cur.fetchall()
        if not rows:
            print("Nothing to score.")
            return 0

        torch, tok, model, order = loaded or load_pipeline(device)
        ids = [r[0] for r in rows]
        titles = [r[1] for r in rows]
        started = time.perf_counter()
        scored = score_titles(titles, torch, tok, model, order, device, batch_size)
        elapsed = time.perf_counter() - started

        print(f"Scored {len(scored)} headlines in {elapsed:.1f}s "
              f"({len(scored)/elapsed:.0f}/s on {device})")
        counts: dict[str, int] = {}
        for label, _ in scored:
            counts[label] = counts.get(label, 0) + 1
        print("  " + "  ".join(f"{k}={counts.get(k, 0)}" for k in LABELS))

        if dry_run:
            print("\n--dry-run: nothing written. Sample:")
            for (label, score), title in list(zip(scored, titles))[:8]:
                print(f"  [{label:<8s} {score:+.3f}] {title[:84]}")
            return 0

        execute_values(cur, WRITE,
                       [(i, l, s) for i, (l, s) in zip(ids, scored)],
                       template="(%s::bigint, %s::text, %s::double precision)")
        conn.commit()
        return len(scored)


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=1000, help="max headlines per pass")
    ap.add_argument("--batch-size", type=int, default=32)
    ap.add_argument("--device", default="cpu", choices=["cpu", "mps", "cuda"])
    ap.add_argument("--rescore", action="store_true",
                    help="re-score every row, not just the unscored ones")
    ap.add_argument("--loop", action="store_true", help="keep running")
    ap.add_argument("--interval", type=int, default=300, help="--loop: seconds between passes")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.loop:
        run_once(args.limit, args.batch_size, args.device, args.rescore, args.dry_run)
        return

    # Load the model once and reuse it across passes.
    loaded = load_pipeline(args.device)
    print(f"Polling every {args.interval}s. Ctrl-C to stop.", flush=True)
    try:
        while True:
            run_once(args.limit, args.batch_size, args.device, False, args.dry_run, loaded)
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nstopping...")


if __name__ == "__main__":
    main()
