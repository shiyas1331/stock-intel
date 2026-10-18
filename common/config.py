import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
HISTORY_DIR = DATA_DIR / "history"

KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:9092")
TICKS_TOPIC = os.getenv("TICKS_TOPIC", "ticks")
NEWS_TOPIC = os.getenv("NEWS_TOPIC", "news")
PG_DSN = os.getenv("PG_DSN", "postgresql://stock:stock@localhost:5432/stockintel")


def _load_yaml():
    with open(ROOT / "config" / "watchlist.yaml") as f:
        return yaml.safe_load(f)


def load_watchlist():
    return _load_yaml()["stocks"]


def load_general_feeds():
    return _load_yaml().get("general_feeds", [])
