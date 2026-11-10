"""Plain-English summary of one symbol, built from rows rather than written by a model.

Every sentence here traces to a number in the database. That is the point: the project is
graded on explainability, and a reader who asks "where did that come from?" can be shown
the query. A language model would write better prose and would also be able to invent a
figure that no row supports, which is a bad trade for a system whose whole claim is that
its outputs are derived.

The vocabulary is deliberately not the pipeline's. Internally an alert says
"volume +4.2 sigma vs its in-session average"; here that becomes "about four times the
usual trading activity", because the reader this is for does not know what a sigma is.
"""
from datetime import datetime, timezone

# Sigma thresholds mapped to words. Anything past the last entry gets the final phrase.
_VOLUME_WORDS = [
    (2.0, "slightly busier than usual"),
    (3.0, "noticeably busier than usual"),
    (4.5, "much busier than usual"),
    (99.0, "extraordinarily busy"),
]

_SEVERITY_WORDS = {
    "HIGH": "significant",
    "MEDIUM": "moderate",
    "LOW": "minor",
}


def _plain_volume(zscore: float | None) -> str | None:
    if zscore is None or zscore < 2.0:
        return None
    for limit, phrase in _VOLUME_WORDS:
        if abs(zscore) < limit:
            return phrase
    return _VOLUME_WORDS[-1][1]


def _ago(ts: datetime | None) -> str:
    """Relative time, because "14:32 on 16 Oct" means less than "about 3 hours ago"."""
    if ts is None:
        return "recently"
    delta = datetime.now(timezone.utc) - ts
    hours = delta.total_seconds() / 3600
    if hours < 1:
        return "in the last hour"
    if hours < 24:
        return f"about {int(round(hours))} hours ago"
    days = int(round(hours / 24))
    return "yesterday" if days == 1 else f"{days} days ago"


def _price_sentence(bar: dict | None) -> str | None:
    if not bar or bar.get("close") is None:
        return None
    close = float(bar["close"])
    parts = [f"{bar['symbol']} last traded at Rs {close:,.2f}"]

    change = bar.get("change_pct")
    if change is not None:
        direction = "up" if change > 0 else "down" if change < 0 else "flat"
        if direction == "flat":
            parts.append("unchanged from the bar before")
        else:
            parts.append(f"{direction} {abs(change):.2f}% on the previous bar")

    sma = bar.get("sma_20")
    if sma:
        gap = (close - float(sma)) / float(sma) * 100
        if abs(gap) < 0.1:
            parts.append("sitting right on its recent average")
        else:
            side = "above" if gap > 0 else "below"
            parts.append(f"{abs(gap):.2f}% {side} its recent average")
    return ", ".join(parts) + "."


def _alert_sentences(alerts: list[dict], counts: dict | None) -> list[str]:
    """`counts` holds the true per-symbol totals; `alerts` is only the recent sample.

    Counting the sample would report the query's LIMIT as though it were a fact about the
    market — which is exactly the kind of claim this module exists to avoid.
    """
    if not alerts and not (counts or {}).get("total"):
        return ["Nothing unusual has been flagged in its recent trading."]
    if not alerts:
        return [f"It has {counts['total']} flagged moments on record."]

    counts = counts or {}
    worst = min(alerts, key=lambda a: a["score"])

    described = []
    total = counts.get("total") or len(alerts)
    bits = [f"{counts[k]} {_SEVERITY_WORDS[s]}"
            for s, k in (("HIGH", "high"), ("MEDIUM", "medium"), ("LOW", "low"))
            if counts.get(k)]
    described.append(
        f"The system flagged {total} unusual {'moment' if total == 1 else 'moments'} "
        f"in its recent trading ({', '.join(bits)})."
    )

    # Lead with the strongest one, in words rather than the stored reason string.
    features = worst.get("features") or {}
    ret = features.get("ret_1")
    detail = []
    if ret is not None:
        detail.append(f"the price moved {abs(float(ret)) * 100:.2f}% "
                      f"{'up' if float(ret) > 0 else 'down'} within a single bar")
    volume = _plain_volume(features.get("vol_zscore"))
    if volume:
        detail.append(f"trading was {volume}")
    if detail:
        # The symbol is already established by the opening sentence; repeating it reads
        # like a template rather than a sentence.
        described.append(
            f"The most striking came {_ago(worst.get('ts'))}, when "
            f"{' and '.join(detail)}."
        )
    return described


def _news_sentences(news: list[dict], summary: dict | None) -> list[str]:
    if not summary or not summary.get("headlines"):
        return ["There is no scored news coverage for it yet, so sentiment is unknown."]

    polarity = float(summary["avg_polarity"])
    count = summary["headlines"]
    if polarity > 0.25:
        mood = "clearly positive"
    elif polarity > 0.08:
        mood = "mildly positive"
    elif polarity < -0.25:
        mood = "clearly negative"
    elif polarity < -0.08:
        mood = "mildly negative"
    else:
        mood = "broadly neutral"

    out = [f"Across {count} recent {'headline' if count == 1 else 'headlines'}, "
           f"coverage reads as {mood}."]

    # Quote the strongest-signed headline, which is what a reader would want to see.
    scored = [n for n in news if n.get("sentiment_score") is not None]
    if scored:
        strongest = max(scored, key=lambda n: abs(float(n["sentiment_score"])))
        if abs(float(strongest["sentiment_score"])) > 0.4:
            lean = "positive" if float(strongest["sentiment_score"]) > 0 else "negative"
            out.append(f'The most strongly {lean} was "{strongest["title"]}".')
    return out


def _forecast_sentence(forecast: dict | None, accuracy: float | None) -> str:
    if not forecast:
        return "There is no direction forecast for it at the moment."
    prob = float(forecast["prob_up"]) * 100
    direction = "higher" if forecast["direction"] == "UP" else "lower"
    sentence = (f"Looking {forecast['horizon_min']} minutes ahead, the model leans "
                f"{direction}, putting the chance of a rise at {prob:.0f}%.")
    if accuracy is not None:
        # Never state the forecast without what it is worth.
        sentence += (f" Treat that lightly: on past data this model was right "
                     f"{accuracy:.1f}% of the time, which is barely better than a coin "
                     f"flip.")
    return sentence


def build_summary(symbol: str, bar: dict | None, alerts: list[dict], news: list[dict],
                  sentiment: dict | None, forecast: dict | None,
                  outlook: dict | None, accuracy: float | None,
                  alert_counts: dict | None = None) -> dict:
    """Assemble the paragraphs. Returns both the text and what it was built from."""
    paragraphs = []
    price = _price_sentence(bar)
    if price:
        paragraphs.append(price)
    paragraphs.extend(_alert_sentences(alerts, alert_counts))
    paragraphs.extend(_news_sentences(news, sentiment))
    paragraphs.append(_forecast_sentence(forecast, accuracy))

    if outlook:
        # No disclaimer here. The caller renders one of its own, and /outlook already
        # carries the canonical wording; repeating it put the same sentence on screen
        # twice. One source, one place.
        paragraphs.append(
            f"Taken together the overall picture is {outlook['label'].lower()}."
        )

    return {
        "symbol": symbol,
        "paragraphs": paragraphs,
        "based_on": {
            "alerts": (alert_counts or {}).get("total", len(alerts)),
            "headlines": (sentiment or {}).get("headlines", 0),
            "has_forecast": forecast is not None,
            "latest_bar": None if not bar else bar.get("ts"),
        },
    }
