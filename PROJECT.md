# Project context for Claude Code

M.Tech final project (Mohamed Shiyas, M25DE1032, School of AI & Data Science):
**Real-Time Stock Market Intelligence Platform** — Kafka + Spark Structured Streaming pipeline
with three ML layers, served by FastAPI to a React Native app. Deadline: ~1 Nov 2026 (2 weeks).
The developer is an experienced Android / React Native engineer; data engineering and Spark are newer.

## Objectives (all five must be met)
1. Real-time pipeline: producer -> Kafka -> Spark Structured Streaming -> PostgreSQL
2. Anomaly detection: Isolation Forest scoring inside Spark micro-batches -> `alerts`
3. News sentiment: FinBERT (`ProsusAI/finbert`) on headlines -> `news.sentiment_*`
4. Price direction forecast: small PyTorch LSTM, trained offline, live inference -> `forecasts`
5. React Native app: live prices, alerts (push), sentiment + headlines, forecast, outlook label

## Decisions already made (don't revisit without asking)
- Market data: yfinance for history (1m = last 7 days, 5m = last 60 days) and live polling every 60 s.
  Replay mode is the primary dev/demo path. Upstox WebSocket is optional, only if time allows.
- Polygon.io and NewsAPI are dropped (Polygon is US-focused; NewsAPI free tier is 24h delayed).
  News = Google News RSS per company + market RSS from ET, Business Standard and LiveMint.
  (Moneycontrol dropped 18 Oct 2026: its RSS now returns 403 to non-browser clients.)
- PostgreSQL only (no ClickHouse, no Timescale).
- LSTM trains on 5-minute bars; predicts UP/DOWN 3 bars (15 min) ahead. Must report accuracy
  against baselines ("repeat last move" and logistic regression).
- FinBERT runs as a separate periodic Python job writing to Postgres, not inside Spark.
- ML scoring inside Spark uses `foreachBatch` with pandas + sklearn/PyTorch (no Spark UDFs);
  load models once, not per batch.
- Trailing indicators (SMA, z-score) read prior bars back from Postgres inside
  `foreachBatch`, so they stay continuous across micro-batch boundaries.
- `common/sparkenv.configure()` pins JAVA_HOME to 17 and PYSPARK_PYTHON to the venv.
  Do NOT set these globally — the Mac's default JDK 21 is Android Studio's runtime.
- PySpark 3.5.9 works fine on pandas 3.0.6 / numpy 2.4.6 (tested incl. Arrow).
- Node: nvm v18.20.4 is the machine default but Expo needs 20+. `app/.nvmrc` pins 22.
  Do NOT change the global nvm default — other projects rely on it.
- The RN app derives the API host from Expo's `hostUri`, so the same build works on
  simulator and device without editing an IP.
- API endpoints are plain `def` (not `async def`): psycopg2 blocks, so FastAPI's
  threadpool is correct and an async endpoint would stall the event loop.
- Spark runs in `local[*]` mode on the Mac, not in Docker. Python 3.11, Java 17, PySpark 3.5.
- Container runtime is **Colima**, not Docker Desktop (no admin password, no licence question).
  `colima start` must be running before `docker compose up -d`.
- Signal label is "Bullish / Neutral / Bearish outlook" with an educational disclaimer
  (not Buy/Sell — SEBI rules on investment advice).
- RN app: Expo, line chart + moving averages first (candlesticks optional),
  polling every 5 s is acceptable before WebSockets. Push via Expo push or FCM.
- Keep every component in its simplest working form first; cut nice-to-haves before evaluation.

## Message contract (Kafka topic `ticks`)
{symbol, ts (bar start, UTC ISO, original market time), open, high, low, close, volume,
 source ("replay"|"yfinance"), produced_at_ms (wall clock, for latency)}

## Evaluation (needed for the report)
End-to-end latency (producer -> DB -> API -> phone), throughput at replay speeds,
anomaly hits on known event days, sentiment vs price-move correlation,
LSTM directional accuracy vs baselines.

## Plan and status
| Day | Work | Status |
|---|---|---|
| 1-2 (19-20 Oct) | Docker (Kafka, Postgres), history download, producer (replay+live), news fetcher | **Done** — ran end-to-end on real data 18 Oct |
| 3 (21 Oct) | Spark Structured Streaming: windows, SMA, volume z-score -> `price_bars` | **Done** — validated against source, 18 Oct |
| 4 (22 Oct) | Minimal FastAPI + RN screen showing prices (end-to-end) | **Done** — live on simulator, 19 Oct |
| 5 (23 Oct) | Isolation Forest training notebook | TODO |
| 6 (24 Oct) | Anomaly scoring in Spark + push alerts; FinBERT job | TODO |
| 7 (25 Oct) | LSTM training + baselines | TODO |
| 8 (26 Oct) | LSTM inference in pipeline; outlook label | TODO |
| 9 (27 Oct) | Full FastAPI (REST + WebSocket) | TODO |
| 10-11 (28-29 Oct) | Full RN app | TODO |
| 12 (30 Oct) | Live market-day run, latency logging | TODO |
| 13-14 (31 Oct-1 Nov) | Evaluation, report, demo video | TODO |

Update the Status column as work completes.
