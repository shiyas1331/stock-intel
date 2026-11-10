# Real-Time Stock Market Intelligence Platform

A streaming pipeline from market data to a phone: Kafka and Spark Structured Streaming
produce windowed OHLCV bars with indicators; three models score them (Isolation Forest for
anomalies, FinBERT for headline sentiment, an LSTM for short-horizon direction); FastAPI
serves the result and a React Native app reads it.

```
config/watchlist.yaml      seed stocks + news aliases + market RSS feeds
db/schema.sql              symbols, price_bars, alerts, news, forecasts
common/                    config, Kafka producer wrapper, bar normalisation, indicators
common/symbols.py          DB-backed watchlist (the app can add to it at runtime)
common/newsmatch.py        decides which headlines actually concern a symbol
ingestion/download_history.py   yfinance -> data/history/{1m,5m}/SYMBOL.parquet
ingestion/producer.py           replay / live -> Kafka topic `ticks`
ingestion/backfill.py           history -> price_bars directly, bypassing Kafka
ingestion/news_fetcher.py       RSS -> Postgres `news` + Kafka topic `news`
spark/stream_bars.py            Kafka `ticks` -> bars + indicators + alerts + forecasts
ml/features.py                  the six anomaly features, computed per session
ml/train_anomaly.py             fits the Isolation Forest, picks severity cut-points
ml/score_anomaly.py             scores bars -> `alerts` (also runs inside Spark)
ml/score_sentiment.py           FinBERT over stored headlines -> `news.polarity`
ml/sequences.py                 builds LSTM windows and the train/test split
ml/train_lstm.py                LSTM + three baselines + McNemar comparison
ml/score_forecast.py            direction forecasts -> `forecasts`
api/main.py                     read-only REST, plus one POST to add a symbol
app/                            Expo React Native client
tools/peek.py                   print messages from a topic
tools/check_api.py              sweep every endpoint and report failures
common/sparkenv.py              pins Java 17 + venv Python for Spark (project-scoped)
```

Days 1–4 below cover the pipeline and the first screen; Days 5–8 cover the three models.
Measured results — and the places where a result is weaker than it looks — are in
`PROJECT.md`.

## What it looks like

Screenshots are full-resolution; click one to read it.

| | |
|---|---|
| ![Watchlist](docs/screenshots/prices.png) | ![Stock detail](docs/screenshots/detail.png) |
| **Watchlist** — sparkline, change % and an alert-count badge per symbol. The search field adds a stock, and its history downloads in the background. | **Stock detail** — price, outlook, and a ranged SMA chart with markers on the bars that raised alerts. |
| ![Plain-English summary](docs/screenshots/summary.png) | ![Outlook](docs/screenshots/outlook.png) |
| **Plain-English summary** — the whole detail page written out server-side, including what the forecast is actually worth. | **Outlook** — forecast and sentiment as one label per symbol, under the model's measured accuracy. |
| ![Compare](docs/screenshots/compare.png) | ![Alerts](docs/screenshots/alerts.png) |
| **Compare** — 2–4 stocks rebased to 100, so a ₹262 stock and a ₹11,000 one sit on the same axis. | **Alerts** — every anomaly with its severity and, in words, the reason it was flagged. |
| ![Headlines](docs/screenshots/news.png) | ![Dark theme](docs/screenshots/dark.png) |
| **Headlines** — each with its FinBERT label, opening in an in-app reader rather than a browser. | **Dark theme** — light, dark, or following the system. |

The summary and outlook screens are the ones worth reading closely. Both print the
forecast's measured accuracy beside the forecast itself — the summary goes as far as
"barely better than a coin flip" — and the outlook header states that the model is not
significantly better than always predicting DOWN. That is deliberate, and Days 7–8
explain why.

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

Running everything, once the models exist, adds two more:

```bash
python -m ingestion.news_fetcher --every-minutes 15   # 5. headlines
python -m ml.score_sentiment --loop --interval 300    # 6. FinBERT
```

Anomaly scoring and forecasting need no process of their own — the Spark job does both as
each batch lands.

### Endpoints

The four the first screen needed:

| Route | Purpose |
|---|---|
| `GET /health` | liveness plus a real database round-trip |
| `GET /symbols` | the watchlist |
| `GET /prices/latest` | newest bar per symbol, with change % — the app's list screen |
| `GET /prices/{symbol}?limit=120` | recent bars, oldest first, ready to chart |

The rest, added over Days 6–10:

| Route | Purpose |
|---|---|
| `GET /symbols/search` | look up a company or ticker to add |
| `POST /symbols` | add one to the watchlist, and start its history download |
| `GET /alerts` | anomaly alerts, filterable by symbol and severity, paged |
| `GET /alerts/summary` | per-symbol counts by severity, for the list badges |
| `GET /news` | headlines with sentiment, filterable by symbol and label, paged |
| `GET /sentiment/summary` | per-symbol average polarity and headline count |
| `GET /forecasts` | raw direction forecasts |
| `GET /outlook` | forecast and sentiment combined into one label per symbol |
| `GET /compare` | several symbols rebased to 100, for the comparison screen |
| `GET /summary/{symbol}` | the detail page in plain English, assembled server-side |

`/alerts` and `/news` page by keyset — `(ts, id) < (cursor_ts, cursor_id)` — rather than
`OFFSET`, which would skip or repeat rows as new ones arrive at the head of the list. Both
return a real `total` alongside the page, because reporting the page size as the total was
making 2,500 alerts look like 20.

`tools/check_api.py` sweeps all of them and reports any that fail. Worth running after any
change to the query layer: a pagination change once left `/summary/{symbol}` returning 500
for every symbol, and the app's own loading text hid it.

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

## Days 5–6 — anomaly detection and sentiment

```bash
python -m ml.train_anomaly                      # fit the Isolation Forest
python -m ml.score_anomaly --backfill           # score every stored bar
python -m ml.score_sentiment --loop --interval 300   # FinBERT over new headlines
```

Scoring also runs inside the Spark job, in `foreachBatch`, so live bars raise alerts as
they land. `--no-alerts` turns that off.

### The features are deliberately dimensionless

`ret_1`, `gap_pct`, `range_pct`, `vol_zscore`, `sma_dev`, `ret_z` — returns and ratios, not
prices. A ₹260 stock and a ₹11,000 one have to be comparable, or the model learns which
symbol it is looking at instead of what unusual looks like.

### Why the trailing windows are session-local

The first version was a market-open detector: it flagged the 09:15 bar 55 times more often
than any other, because an overnight gap looks enormous next to intraday volatility. The
trailing windows now reset at each session boundary, so a bar is judged against its own
day. That brought the opening-bar rate down to 4.4x — still elevated, which is correct,
because the open genuinely is more volatile.

Severity cut-points come from percentiles of the *training* score distribution (0.5 / 2 /
5%), so "high" means rare against history rather than rare within whatever batch happened
to arrive.

Alerts are rate-limited to one per symbol per 15 minutes, because a real event spans
several bars and would otherwise arrive as a burst of near-identical notifications. Live
scoring seeds that cooldown from the table so it carries across micro-batches; a full
recompute seeds it empty instead, or it suppresses alerts against the very rows it is
about to replace and writes fewer than it reports.

### Headline relevance

FinBERT is asked for a signed polarity, `p(positive) − p(negative)`, not its confidence: a
confidently negative headline and a confidently positive one must not look alike.

Headlines that do not concern the symbol are flagged rather than deleted, so the filter's
own effect stays measurable. It matters more than it sounds — flagging 224 off-topic rows
moved three symbols' average polarity across zero, and every one of SUNPHARMA's eight
stored headlines turned out to be about other companies. The table is in `PROJECT.md`.

## Days 7–8 — forecasting

```bash
python -m ml.train_lstm                 # LSTM + baselines + McNemar
python -m ml.score_forecast --backfill  # forecasts for stored bars
```

Like the anomaly scorer, this also runs live in `foreachBatch`; `--no-forecasts` disables
it. A 5,153-parameter LSTM over 24 bars of 5-minute data, predicting direction 3 bars
(15 minutes) ahead, trained on 36,310 windows and tested on the last 9 trading days.

| model | test accuracy | AUC | predicts UP |
|---|---|---|---|
| majority class (DOWN) | 51.10% | — | 0.0% |
| repeat last move | 49.10% | 0.488 | 47.3% |
| logistic regression | 50.39% | 0.511 | 35.8% |
| **LSTM** (5,153 params) | **51.83%** | **0.517** | 52.5% |

Topping that table is not the same as being better, because all four are scored on the same
windows — the comparison is paired, so it needs McNemar's test rather than a look at the
accuracy column:

| LSTM vs | wins | losses | p | verdict |
|---|---|---|---|---|
| majority (DOWN) | 1341 | 1304 | 0.484 | **not significant** |
| repeat last move | 1822 | 1684 | 0.021 | significant |
| logistic regression | 866 | 793 | 0.077 | not significant |

**The honest reading: the LSTM beats the naive momentum baseline and is not
distinguishable from always predicting DOWN.** Its 0.73-point edge over the majority class
is about one standard error here, and AUC 0.517 is barely above chance.

That is the expected result. Fifteen-minute direction from price history alone is close to
a coin flip, and a model claiming otherwise on this data would deserve suspicion rather
than applause. The consequence is a product decision: the app never shows a bare UP/DOWN.
The outlook card carries the measured accuracy and says in words that the model is not
significantly better than always guessing DOWN.

## The app

```bash
cd app && npx expo run:android      # development build, not Expo Go
```

A development build is required: the app uses `expo-notifications` and
`react-native-webview`, neither of which Expo Go can load.

| Screen | What it shows |
|---|---|
| Prices | the watchlist with sparklines, change %, alert badges; search adds a stock |
| Outlook | the combined forecast + sentiment label per symbol |
| Compare | 2–4 stocks rebased to 100, with a comparison table |
| Alerts | every anomaly, filterable by severity and symbol |
| News | headlines with sentiment, opening in an in-app reader |
| Detail | price, outlook, ranged SMA chart with alert markers, and tabs for summary, alerts and headlines |

Notes worth keeping:

- The detail and article screens overlay the tabs rather than replacing them, so returning
  from a stock keeps the list exactly where it was.
- Every transition goes through one component (`src/Appear.tsx`) so they stay in step.
  Tabs cross-fade: fading one out and only then mounting the next left a fifth of a second
  of blank screen.
- Collapsing controls still show their current value, so a collapsed filter never hides the
  fact that it is filtering.
- Loading states are skeletons shaped like the content they are waiting for, not spinners.
- Alert notifications deep-link to the symbol they are about.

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
- Headline matching lives in `common/newsmatch.py`. Uppercase aliases match case-sensitively
  so "LT" does not catch every "alt"; per-symbol exclude lists override the aliases. A
  headline that matches nothing is stored and flagged, never dropped — the relevance
  filter's effect has to stay measurable.
- The watchlist is a database table, not the YAML file. `config/watchlist.yaml` seeds it on
  first run; after that the app can add symbols and each carries its own history-download
  status (pending / ready / failed).
- Backfilling writes to Postgres directly rather than through Kafka. Spark's watermark
  drops events older than it, which is exactly what historical data is — a backfill sent
  through the topic silently loses almost everything.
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
