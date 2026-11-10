"""Hit every endpoint and report its status. Run it after changing api/main.py.

    python -m tools.check_api

Exists because a shared SQL change broke /summary for every symbol and nothing noticed:
the queries it reuses gained two parameters, its own call site did not, and the app showed
a placeholder that made the failure look like work in progress. Endpoints that reuse one
another's queries are exactly the ones a targeted test misses.
"""
import argparse
import json
import sys
import urllib.error
import urllib.request

PATHS = [
    "/health",
    "/symbols",
    "/symbols/search?q=tata",
    "/prices/latest",
    "/prices/latest?spark=24",
    "/prices/TCS?limit=5",
    "/alerts?limit=5",
    "/alerts?limit=5&severity=HIGH",
    "/alerts/summary",
    "/news?limit=5",
    "/news?limit=5&label=positive",
    "/sentiment/summary",
    "/forecasts?limit=5",
    "/outlook",
    "/compare?symbols=TCS,INFY",
    "/summary/TCS",
]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    args = ap.parse_args()

    failures = []
    for path in PATHS:
        try:
            with urllib.request.urlopen(args.base + path, timeout=20) as res:
                body = json.load(res)
            # A 200 carrying an empty body is still a failure for these: every one of
            # them should describe something.
            empty = isinstance(body, dict) and not body
            status = "ok" if not empty else "EMPTY"
        except urllib.error.HTTPError as exc:
            status = f"HTTP {exc.code}"
        except Exception as exc:  # noqa: BLE001
            status = f"{type(exc).__name__}: {exc}"
        if status != "ok":
            failures.append((path, status))
        print(f"  {path:<34s} {status}")

    if failures:
        print(f"\n{len(failures)} endpoint(s) failing:")
        for path, status in failures:
            print(f"  {path}  ->  {status}")
        sys.exit(1)
    print(f"\nAll {len(PATHS)} endpoints responded.")


if __name__ == "__main__":
    main()
