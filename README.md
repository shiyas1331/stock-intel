# Real-Time Stock Market Intelligence Platform — ingestion layer (Days 1–2)

What's here: Kafka + Postgres via Docker, historical data download, a Kafka producer
(replay + live modes), a news fetcher (Google News + market RSS), and the full DB schema
that later stages (Spark, Isolation Forest, FinBERT, LSTM, FastAPI) write into.

```
config/watchlist.yaml      15 NIFTY stocks + news aliases + market RSS feeds
db/schema.sql              price_bars, alerts, news, forecasts (auto-created by Postgres)
common/                    config, Kafka producer wrapper, bar normalisation
ingestion/download_history.py   yfinance -> data/history/{1m,5m}/SYMBOL.parquet
ingestion/producer.py           replay / live -> Kafka topic `ticks`
ingestion/news_fetcher.py       RSS -> Postgres `news` + Kafka topic `news`
tools/peek.py                   print messages from a topic
```

## Setup (once)

```bash
brew install python@3.11 colima docker docker-compose openjdk@17
mkdir -p ~/.docker/cli-plugins
ln -sfn /opt/homebrew/opt/docker-compose/bin/docker-compose ~/.docker/cli-plugins/docker-compose
```

Homebrew's `docker` formula ships the CLI only, so the compose plugin needs that symlink —
without it `docker compose up -d` fails with `unknown shorthand flag: 'd'`.

```bash
cp .env.example .env
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
colima start --cpu 4 --memory 8 --disk 60    # once per machine; then on each reboot: colima start
docker compose up -d                 # Kafka :9092, Kafka UI :8080, Postgres :5432
```

Colima replaces Docker Desktop: no admin password, no GUI, no licence question. It must be
running before any `docker` command; `colima status` tells you whether it is.

Kafka UI at http://localhost:8080 shows topics and messages (useful screenshots for the report).

## Day 1–2 checklist

```bash
# 1. History (re-run every few days: files merge, so 1m history keeps growing)
python -m ingestion.download_history

# 2. Replay into Kafka (terminal A)
python -m ingestion.producer --mode replay --speed 60 --loop

# 3. Confirm messages arrive (terminal B)
python -m tools.peek ticks -n 10

# 4. News
python -m ingestion.news_fetcher --once --dry-run     # check headlines look sensible
python -m ingestion.news_fetcher --every-minutes 15   # store + publish

# 5. Live mode (weekdays 9:15–15:30 IST)
python -m ingestion.producer --mode live --poll-seconds 60
```

Check Postgres:
```bash
docker exec -it postgres psql -U stock -d stockintel -c "select symbol, count(*) from news group by 1;"
```

## Notes

- Event timestamps (`ts`) are the original market times in both modes, so Spark's event-time
  windows are correct at any replay speed. `produced_at_ms` is wall-clock time for latency metrics.
- Replay caps overnight gaps at 5 market minutes, so multi-day replays don't stall.
- Live yfinance data is near-real-time (1-minute bars, polled). The newest bar is skipped
  because it is still forming.
- Hosts in `.env` are `127.0.0.1`, not `localhost`: `localhost` resolves to `::1` first and
  librdkafka logs a connection-refused line per broker before falling back to IPv4. Kafka's
  `EXTERNAL` listener is advertised as `127.0.0.1` for the same reason.
- Kafka's log dir is on a named volume (`kafkadata`), so recreating the container keeps the
  topics. `docker compose down -v` still wipes both Kafka and Postgres.
- News alias matching is keyword-based: "SBI Life" will match SBIN. Tighten aliases in
  `watchlist.yaml` if a stock picks up noise.
- Before Day 3 (Spark): Java 17 is already installed (Temurin 17.0.20). Export it, since the
  default JDK on this machine is 21:
  `export JAVA_HOME=$(/usr/libexec/java_home -v 17)`, then `pip install pyspark==3.5.*`.
- **Unverified risk for Day 3:** pip resolved pandas 3.0 and numpy 2.4 (both brand-new majors).
  Days 1–2 work fine on them, but PySpark 3.5's Arrow conversion predates pandas 3. If
  `toPandas()` / `foreachBatch` breaks, pin `pandas>=2.1,<3` and `numpy<2.3` in requirements.txt
  and rebuild the venv — the Parquet files on disk are unaffected.
