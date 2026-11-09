"""Decide which watchlist symbol, if any, a headline is really about.

Used when fetching (to reject Google News "related coverage" that is not about the company
whose name was queried) and when auditing rows already stored, so both answer the question
the same way.

Matching rules, per `config/watchlist.yaml`:
  * An ALL-UPPERCASE alias is matched case-sensitively. "ITC" is a company; "itc" inside
    some other acronym is not, and a case-insensitive short alias is the main source of
    false positives.
  * Any other alias is matched case-insensitively.
  * Both are anchored on word boundaries written as (?<!\\w)...(?!\\w) rather than \\b,
    because aliases such as "L&T" begin and end on non-word characters, where \\b would
    not do what it looks like it does.
  * An `exclude` hit rejects the headline for that symbol even if an alias matched: the
    exclude names a specific sibling company ("HDFC Life"), so it is the stronger signal.
"""
import re

_BOUNDED = r"(?<!\w)(?:{})(?!\w)"


def _compile(terms: list[str], ignore_case: bool) -> re.Pattern | None:
    if not terms:
        return None
    body = "|".join(re.escape(t) for t in terms)
    return re.compile(_BOUNDED.format(body), re.IGNORECASE if ignore_case else 0)


class SymbolMatcher:
    """Built once from the watchlist and reused; compiling these per headline is waste."""

    def __init__(self, stocks: list[dict]):
        self.symbols = [s["symbol"] for s in stocks]
        self._exact: dict[str, re.Pattern | None] = {}
        self._loose: dict[str, re.Pattern | None] = {}
        self._deny: dict[str, re.Pattern | None] = {}
        for s in stocks:
            aliases = s.get("aliases") or [s["name"]]
            # isupper() is True for "L&T" and "RIL" but False for "HDFC Bank" or "Jio",
            # which is exactly the split we want.
            self._exact[s["symbol"]] = _compile(
                [a for a in aliases if a.isupper()], ignore_case=False)
            self._loose[s["symbol"]] = _compile(
                [a for a in aliases if not a.isupper()], ignore_case=True)
            self._deny[s["symbol"]] = _compile(s.get("exclude") or [], ignore_case=True)

    def matches(self, symbol: str, title: str) -> bool:
        deny = self._deny.get(symbol)
        if deny is not None and deny.search(title):
            return False
        exact = self._exact.get(symbol)
        if exact is not None and exact.search(title):
            return True
        loose = self._loose.get(symbol)
        return loose is not None and loose.search(title) is not None

    def symbols_for(self, title: str) -> list[str]:
        """Every symbol a headline names — a market-wide story can be about several."""
        return [s for s in self.symbols if self.matches(s, title)]
