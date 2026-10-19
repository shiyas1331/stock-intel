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
spark/stream_bars.py            Kafka `ticks` -> windowed OHLCV + indicators -> `price_bars`
api/main.py                     read-only REST over `price_bars`
app/                            Expo React Native client
common/sparkenv.py              pins Java 17 + venv Python for Spark (project-scoped)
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

## Day 3 — Spark Structured Streaming

```bash
# terminal A: the stream processor
python -m spark.stream_bars

# terminal B: feed it
python -m ingestion.producer --mode replay --speed 60 --loop
```

Reads `ticks`, aggregates into event-time tumbling windows (`min_by`/`max_by` on `ts` pick
open and close, so the result does not depend on arrival order), computes SMA-5, SMA-20 and
a 20-bar volume z-score, and upserts into `price_bars`.

Useful flags: `--window-minutes 5`, `--trigger-seconds`, `--watermark-minutes`,
`--from-beginning` (replay the whole topic), `--max-offsets-per-trigger`.

Verified on 18 Oct: OHLCV matches the source Parquet exactly, and all three indicators match
an independent pandas recomputation to within 2e-13 over 1,065 bars.

### Why indicators are computed in pandas, not Spark

SMA and the z-score are trailing windows over *previous* bars, which a streaming aggregation
cannot see. Each micro-batch therefore reads the last 20 bars per symbol back from Postgres,
computes the indicators with pandas, and upserts. Two consequences worth knowing:

- Indicators stay continuous across batch boundaries — they do not reset each micro-batch.
- The whole job is idempotent. Re-running the same offsets rewrites identical rows, so a
  crash and restart cannot double-count.

### Latency

End-to-end producer-to-Postgres was 14-24 s (mean 18.8 s) at 60x replay. That is dominated by
two deliberate settings, not by processing:

| Component | Contribution |
|---|---|
| `--trigger-seconds 10` | 0-10 s, whichever part of the interval the bar lands in |
| `--watermark-minutes 2` | 2 s of wall clock at 60x replay |
| window close + Spark + upsert | ~3-5 s |

Lower both to cut it. This figure is **not** comparable to the ~12 ms in the Day 1-2 notes:
that measured raw Kafka delivery, this measures the full windowed pipeline.

## Day 4 — API and the React Native screen

Four terminals, in this order:

```bash
colima start && docker compose up -d            # 1. infrastructure
python -m spark.stream_bars                     # 2. stream processor
python -m ingestion.producer --mode replay --speed 60 --loop   # 3. data
uvicorn api.main:app --host 0.0.0.0 --port 8000 # 4. API
```

Then the app:

```bash
cd app && npm start
```

Press `i` for the iOS simulator. `--host 0.0.0.0` on uvicorn matters — bound to localhost
the simulator reaches it but a physical phone cannot.

### Endpoints

| Route | Purpose |
|---|---|
| `GET /health` | liveness plus a real database round-trip |
| `GET /symbols` | the watchlist |
| `GET /prices/latest` | newest bar per symbol, with change % — the app's list screen |
| `GET /prices/{symbol}?limit=120` | recent bars, oldest first, ready to chart |

### Node version

Expo needs Node 20+, but nvm's default on this machine is v18.20.4. `app/.nvmrc` pins 22,
so `nvm use` inside `app/` picks it up. The global default is deliberately left alone.

### How the app finds the API

It reads Expo's `hostUri` — the address already serving the JS bundle — and talks to port
8000 on that same host. One build works on the simulator and on a physical phone, and it
survives the laptop changing networks. No IP to edit.

### End-to-end latency

| Hop | Time |
|---|---|
| producer -> Postgres (Spark) | ~21 s |
| Postgres -> API | ~22 ms |
| API -> phone (5 s poll) | 0-5 s |
| **Total** | **~21-26 s** |

Spark's 10 s trigger and 2 min watermark dominate; the API is noise by comparison. Day 9's
WebSocket removes the polling leg, and lowering the trigger shrinks the rest.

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
- Spark needs nothing exported in your shell. `common/sparkenv.configure()` pins JAVA_HOME
  to Java 17 and points Spark's workers at this venv, scoped to this project — deliberately
  not global, because the machine's default JDK 21 is Android Studio's bundled runtime.
- The two faults worth knowing about, both resolved:
  - Spark launches workers with whatever `python3` is on PATH. On macOS that is the system
    3.9, which fails with `PYTHON_VERSION_MISMATCH` against the 3.11 driver. Fixed by
    `PYSPARK_PYTHON`.
  - PySpark 3.5 does not run on Java 21, and the error it raises never mentions Java.
- **The pandas 3 risk did not materialise.** PySpark 3.5.9 runs correctly on pandas 3.0.6 and
  numpy 2.4.6, Arrow conversion included (tested 18 Oct). No pinning needed.
