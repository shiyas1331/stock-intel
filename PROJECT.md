# Project context and plan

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
- A streaming job consumes bars of one width (`--source-interval`, 1 by default) and
  aggregates them into windows of another (`--window-minutes`). Five 1-minute bars make one
  5-minute bar exactly — first open, largest high, smallest low, last close, volumes summed
  — which is the aggregation the job already ran. Before this, each job filtered the topic
  for its own width, and since live polling only ever produces 1-minute bars, the 5-minute
  job sat idle through every live session: on 6 Nov all 1,532 of its bars had a NULL
  `produced_at_ms`, meaning every one came from the backfill writing straight to Postgres,
  and the newest forecast was 9 Nov while 1-minute bars were current to 20 Nov. Verified by
  replaying 1-minute bars and checking a built bar against the same window computed from the
  1-minute rows: RELIANCE 09:15 on 6 Nov gave 1295.60 / 1306.00 / 1295.60 / 1301.60 / 591757
  both ways. One width per job, never a mixture — the topic can carry both for the same
  symbol and minute, and summing both would double the volume silently.
- FinBERT runs as a separate periodic Python job writing to Postgres, not inside Spark.
- Anomaly features (`ml/features.py`) are all dimensionless, so one Isolation Forest covers
  the whole watchlist instead of one model per symbol on a week of data each.
- Anomaly trailing windows are computed **per session**, not from the `sma_20` /
  `vol_zscore` columns in `price_bars`. Day 3 rolls those straight across the overnight
  break, so at 09:16 IST the "20-bar average" still describes yesterday afternoon and the
  overnight gap reads as a 2-3% trend deviation. Fitted on them the model became a
  market-open detector (first bar of a session: 0.3% of rows, 16.5% of HIGH alerts, 55x
  over-represented). Recomputing per session cut that to 4.4x. Cost: the first ~5 minutes
  after the open are unscorable warm-up and never alert.
- Alert severity comes from percentiles of the training score distribution, stored in the
  model artifact, not from sklearn's `predict()`. Isolation Forest has no labels, so
  "anomalous" is only ever a rank within a distribution; fixed cut-points keep the alert
  rate steady and give three severities instead of one class.
- Anomaly holdout is the trailing slice of the period, never a random split: consecutive
  bars share a 20-bar window, so a random split would leak a bar's neighbours into both
  halves and flatter the holdout for reasons that say nothing about live behaviour.
- `alerts` has `UNIQUE (symbol, ts)` and the writer upserts, so replaying the same offsets
  rewrites the same alerts instead of piling up duplicates — the property `price_bars`
  already had.
- Alerts use a 15-minute per-symbol cooldown; a symbol alerts again inside that window only
  if severity has *risen*. Without it one real event fires 3-5 alerts in a row (measured:
  781 of 1,654 candidates, 47%, were such repeats).
- Scoring runs in its own transaction *after* the bars are committed, and any exception is
  caught and logged. Bars are the primary product and a model fault must never stop
  ingestion.
- The lead-in query in `stream_bars` is anchored on the batch's earliest event time
  (`ts < min(new.ts)`), not simply the newest rows in the table. Those coincide while the
  stream only moves forward, but reprocessing a day already in the table otherwise hands
  the batch lead-in from the *end* of that day, so its first trailing windows are built
  from too few bars. Found on 9 Nov when streaming and backfill disagreed on 16 Oct; after
  the fix the two agree bar for bar, which is the regression test.
- Headlines are matched against the company's aliases before being stored, even when the
  Google News query already named that company (`common/newsmatch.py`). Google answers a
  quoted company query with "related coverage" too, so trusting the query filed unrelated
  stories under a symbol — "USD / INR Exchange Rate Today" arrived under both RELIANCE and
  TCS, and only 54% of the first 491 rows named their own symbol. On live data the filter
  drops 120 of 328 Google results (37%). Precision is preferred to reach: a mis-filed
  headline corrupts that symbol's sentiment average, a missed one only thins it.
- Alias matching: ALL-UPPERCASE aliases (TCS, RIL, SBI, L&T) match case-sensitively so a
  lowercase acronym cannot trigger them; everything else matches case-insensitively. Each
  stock also has an `exclude` list for siblings that share a prefix but trade separately
  (HDFC Life vs HDFC Bank, Reliance Power vs Reliance Industries, LTIMindtree vs L&T,
  ITC Hotels vs ITC, Bajaj Auto vs Bajaj Finance). An exclude hit always wins.
- Bare "Bajaj" and bare "Axis" are deliberately NOT aliases — too many separately listed
  companies share them.
- Off-topic headlines are **flagged, never deleted**: `news.relevant` is set by the same
  matcher, and the API and the sentiment summary read only relevant rows. Deleting was
  considered and rejected for two reasons — Google News is queried with `when:1d`, so a
  deleted headline can never be re-fetched, and the off-topic rows are themselves the
  evidence for the relevance measurement quoted below. Flagging gives the same clean
  averages, reversibly.
- `python -m ingestion.news_fetcher --audit` re-checks stored rows and is read-only;
  `--audit --reclassify` updates the flag. Kept as a command, not ad-hoc SQL, because the
  aliases will change again. There is deliberately no delete mode.
- `/sentiment/summary` enforces `relevant` server-side rather than trusting the caller:
  that average is what objective 3 correlates against price moves, so it must not be
  possible to request a contaminated one by accident. `/news?relevant_only=false` still
  returns everything, which is what the relevance measurement is drawn from.
- `news.sentiment_score` is a **signed polarity**, p(positive) - p(negative) in [-1, 1],
  not the winning label's confidence. The evaluation correlates sentiment against price
  moves, which needs one signed axis; a confidence score would make strong-negative and
  strong-positive look identical. `sentiment_label` keeps FinBERT's argmax.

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
- The phone runs an Expo **development build**, not Expo Go: Expo Go dropped Android remote
  push in SDK 53, and objective 5 needs push alerts. `app/android/` is generated by
  `expo prebuild` and stays gitignored (continuous native generation) — never edit it by
  hand, it is regenerated.
- Test device is a Samsung Galaxy A35 (SM-A356E, Android 15) over USB. `adb reverse
  tcp:8000 tcp:8000` points the phone's localhost at the Mac's API, so the demo does not
  depend on both being on the same Wi-Fi.
- The build needs `ANDROID_HOME`, node 22 (`app/.nvmrc`) and JDK 17 set **per command**,
  not globally — same reason as `common/sparkenv.py`.
- `SafeAreaView` from `react-native` is a no-op on Android, and Android 15 forces
  edge-to-edge, so the title drew under the status-bar clock and the last row was clipped
  by the navigation bar. Fixed with `react-native-safe-area-context`
  (`SafeAreaProvider` + `edges={["top","bottom"]}`); do not reintroduce the built-in one.
- API endpoints are plain `def` (not `async def`): psycopg2 blocks, so FastAPI's
  threadpool is correct and an async endpoint would stall the event loop.
- Spark runs in `local[*]` mode on the Mac, not in Docker. Python 3.11, Java 17, PySpark 3.5.
- Container runtime is **Colima**, not Docker Desktop (no admin password, no licence question).
  `colima start` must be running before `docker compose up -d`.
- Signal label is "Bullish / Neutral / Bearish outlook" with an educational disclaimer
  (not Buy/Sell — SEBI rules on investment advice).
- RN app: Expo, line chart + moving averages first (candlesticks optional),
  polling every 5 s is acceptable before WebSockets. Push via Expo push or FCM.
- App navigation is a `useState` tab switcher with the symbol detail overlaying it, not a
  navigation library: four screens one level deep do not justify the dependency, and a
  native nav library would mean another rebuild.
- The price chart is hand-drawn in `react-native-svg` (three polylines on a shared scale),
  not a chart library. It also starts a new subpath wherever `sma_20` is null, so the line
  is not drawn through its own warm-up period.
- In the news list the colour follows FinBERT's **label**, not a threshold on the polarity
  number. Thresholding independently let the two disagree on screen — a headline labelled
  "Neutral" with polarity +0.18 rendered green, which reads as a rendering fault. The
  signed number beside the label already carries the strength.
- The sentiment dot on the price list greys out below |0.15| average polarity: under that
  FinBERT is mostly saying "neutral", and a strong colour would overstate it.
- Filters go to the API, sorting stays on the client. Alert severity and sentiment label
  narrow a set the phone holds only part of (60 of 873 alerts), so filtering client-side
  would silently filter the page rather than the data. The price list is the whole
  watchlist — fifteen rows already in memory — so a comparator reorders it instantly where
  a round trip would add visible delay.
- `FilterBar` is a wrapping `View`, not a horizontal `ScrollView`. The ScrollView collapsed
  to less than its content's height inside the flex column and clipped every chip label
  through the middle; `flexWrap` also degrades better on a narrow screen, where a
  ScrollView hides chips off-edge instead of showing them.
- App API helpers take an options object (`fetchAlerts({symbol, severity, limit})`), not
  positional arguments. These all end with an optional `AbortSignal`, and an omitted middle
  argument slid the signal into the symbol slot — caught by TypeScript once, and it would
  not be caught whenever the types happen to line up.
- Per-symbol alert counts come from `/alerts/summary`, not from tallying the alert rows the
  phone has loaded: it holds 60 of 873, so a local count would understate most symbols. The
  badge is coloured by the symbol's *worst* severity, so HDFCBANK (8 MEDIUM, no HIGH) reads
  amber while the rest read red.
- Alerts are marked on the symbol chart by event time, and markers whose bar is outside the
  plotted window are dropped rather than clamped to an edge — clamping would claim an
  anomaly happened at a time it did not. They draw under the price line so a marker never
  hides the move it refers to.
- Chart ranges are 1h / 2h / Day, where Day is 375 bars — one full NSE session
  (09:15-15:29), so the label is literally true rather than approximately.
- Pull-to-refresh on the Prices tab refreshes prices, sentiment and alert counts together.
  Refreshing only the list would leave the dots and badges visibly stale next to
  freshly-updated numbers. (It was lost on 9 Nov when App.tsx was split into screens, and
  restored the next day — the screens did not inherit the RefreshControl.)
- Headlines open in an in-app WebView (`ArticleScreen`), not the browser app. The stored URL
  is a Google News redirect: news.google.com answers it with HTTP 200 and an **empty body**,
  then hops to the publisher in JavaScript, which takes two to four seconds. So the spinner
  is load-bearing — without it the WebView shows a blank page for several seconds and looks
  broken. `onNavigationStateChange` holds the spinner until the URL leaves news.google.com,
  rather than clearing when the interstitial itself finishes loading.
- The WebView surface is **white**, not the app's dark background. Publisher pages are
  light-themed and many leave the body background unset, so a dark surface shows through
  behind their dark text and the article renders black-on-black. The app's own chrome around
  it stays dark. There is also an "Open ↗" escape hatch, because paywalls and consent walls
  are a fact of news sites.
- `react-native-webview` 14 ships two disagreeing type declarations — `index.d.ts` says
  `class WebView` with `goBack()`, `lib/WebView.d.ts` says a plain FunctionComponent with no
  ref — and under React 19's types the class form makes the props resolve to `never` as soon
  as a ref is attached. The runtime is a forwardRef exposing those methods, so the component
  is narrowed to a `WebViewHandle` shape rather than cast to `any`.
- Hardware back is wired with `BackHandler`: article -> list, symbol -> tabs, tab root ->
  exits (handler returns false and the OS takes it). Inside an article it first retraces the
  WebView's own history, so following a link and pressing back returns to the article rather
  than dumping the reader back to the list. Without any of this the hardware button closed
  the app from every screen, which on Android reads as broken rather than unfinished.
- RN 0.88 removed `StyleSheet.absoluteFillObject`, and `absoluteFill` is a registered style
  ID that cannot be spread — absolute overlays write their own position.
- The forecast model trains from `data/history/5m`, not `price_bars`. The table holds only
  1-minute rows, and the saved 5-minute history covers 60 trading days against the
  1-minute history's 7 — for a sequence model that outweighs reading through the live
  table. Day 8 inference must read `price_bars`, so the pipeline needs a
  `--window-minutes 5` run before then.
- Forecast sequences reuse `ml/features.py`, so both ML layers share one feature
  definition. A window and its label stay inside one trading session: a window spanning
  the overnight break would feed the model a 17-hour jump as if it were five minutes.
- Windows are built by position and then checked against the clock — a window whose span
  is not exactly `(seq_len - 1) x window_minutes` is dropped. The session splitter should
  already guarantee contiguity; the check is there because "should" is not "does". It
  currently drops none, which is the useful result.
- Flat windows (close unchanged over the horizon) are dropped rather than forced into a
  class: 1,072 of them, and labelling them would teach the model to call direction on bars
  that had none.
- The split is by whole trading day, never random. Consecutive windows overlap by 23 of
  24 bars, so a random split puts near-copies in train and test and the test score stops
  meaning anything.
- Model selection is on validation **AUC**, not accuracy. At these odds accuracy turns on
  a handful of borderline windows and would pick a model by luck.
- The 5-minute replay starts Spark from **latest** offsets, not `--from-beginning`. The
  topic still held 1-minute messages for 16 Oct, and a 5-minute window job would have
  aggregated those alongside the new 5-minute bars, double-counting volume for that day.
- The history read widens to whatever the deepest consumer needs: indicators want 20 bars,
  the direction model wants its 24-bar window plus the feature warm-up. One read at the
  widest depth beats two queries over overlapping ranges.
- Both models check their bar width against the job's and exit if it differs. A 1-minute
  anomaly model asked to read 5-minute bars would otherwise fail silently rather than
  loudly, which is the expensive kind of wrong.
- Training writes `models/forecast_lstm.json` beside the checkpoint, and the API reads
  that rather than importing torch to quote one number. The sidecar is tracked in git
  (unlike the weights) because it records the measured evaluation.
- The outlook label weights forecast and sentiment equally on paper, but the forecast's
  tilt is small by construction — `prob_up` sits near 0.5 — so sentiment dominates in
  practice. That is the right balance while the forecast is not significantly better than
  a constant, and the components are returned beside the label so a reader can see which
  signal moved it.
- The app shows the forecast **with its measured accuracy next to it**, on both the Outlook
  tab and the symbol card, including the words "not significantly better than always
  predicting DOWN". A bare Bullish/Bearish pill would claim more than the pipeline can
  support, and an examiner reading the evaluation chapter would notice the mismatch.
- Alert notifications are **local, not server push**, and the report must say so. The app
  polls `/alerts` anyway, so it already knows when a HIGH alert appears and posts the
  notification itself — no Firebase project and no device-token registry. The user-visible
  behaviour is identical, but nothing is delivered while the app is closed, which is
  precisely what remote push would add. Objective 5's "alerts (push)" is therefore only
  partly met.
- Only HIGH alerts notify. 123 of the 873 alerts are HIGH; notifying on MEDIUM and LOW
  would teach the user to swipe them away, which is worse than silence.
- The notification watermark is seeded on first load **without** firing, so opening the app
  does not post one notification per alert already in the table.
- Notifications are posted with a bare `{ channelId }` trigger, which expo documents as
  "deliver immediately" on that channel. `trigger: null` also delivers immediately but
  drops the channel, and the post then lands on expo's fallback channel — which appears in
  Android's notification settings as a generic entry rather than "Market alerts".
- Tapping an alert notification opens that symbol's detail screen, via
  `useLastNotificationResponse`. That hook is used rather than a response listener because
  it also covers the cold-start case, where the tap is what launched the app and the
  response arrives before React has mounted.
- `/summary/{symbol}` is **template-generated, not written by a language model**. Every
  sentence traces to a row, which is the property being graded; a model would write better
  prose and could also state a figure no row supports. The vocabulary is deliberately not
  the pipeline's — "volume +4.2σ" becomes "much busier than usual", because the reader it
  is for does not know what a sigma is.
- The summary's alert counts come from a dedicated COUNT query, never from the length of
  the sampled list. The first version counted the rows it had fetched and so reported the
  query's `LIMIT 20` as a fact about the market; AXISBANK has 68.
- The summary carries no disclaimer of its own. `/outlook` holds the canonical wording and
  the app renders it once per screen; having both put the same sentence on screen twice.
- The comparison chart rebases every series to 100 at the start of the window. MARUTI
  trades near Rs 11,500 and ITC near Rs 262, so raw closes on a shared axis render ITC as a
  flat line along the bottom and say nothing about how either moved. Rebasing is the same
  reasoning that makes the ML features dimensionless.
- `/compare` returns raw closes and lets the client rebase: the rebasing belongs to the
  chart, while the figures printed beside it (last price, change) must stay real.
- Comparison points are placed by **timestamp**, not by index. About 4% of bars are missing
  from the source and those gaps do not fall on the same minute for every symbol, so index
  alignment would quietly shift one series against another along the time axis.
- The comparison table's headline figure is the move across the plotted window, not the
  last bar's change — the only number that compares fairly between stocks at very
  different prices.
- The comparison series palette avoids pairing the usual up-green with a down-red, since
  the colours here identify stocks rather than direction and have to stay distinguishable
  for common red/green colour-vision deficiencies.
- The app has light and dark palettes with identical keys, picked by a context. Every
  stylesheet is a function of the palette (`makeStyles(C)` + `useMemo`), because
  `StyleSheet.create` runs once at import and would otherwise bake one theme in — that is
  the whole reason a theme switch is a refactor rather than a setting.
- The light palette is **not** the dark one inverted. Green and red both need more weight
  on a pale background to reach the same contrast, and `dim` has to darken rather than
  lighten; a literal inversion produces text that differs from the background and is still
  unreadable.
- The theme toggle cycles Auto / Light / Dark. Auto follows the OS and is the only setting
  that survives a restart, since the OS is holding it; a manual choice lasts the session.
  Persisting it would mean adding a storage module for one boolean.
- Comparison series colours are fixed across themes: they identify stocks rather than
  direction, and recolouring them per theme would make two screenshots disagree about
  which line is which.
- The detail and article screens are absolutely positioned, so they sit outside
  `SafeAreaView`'s padding and need `useSafeAreaInsets()` applied directly — without it
  the screen's header drew over the status-bar clock.
- The detail page's section tabs are pinned with `stickyHeaderIndices`. Scrolling a
  hundred alerts otherwise left no way back to Summary or Headlines without scrolling all
  the way up. The indices count direct children, so the content above and below is grouped
  into one block each — the conditional price and outlook blocks would otherwise shift the
  index as they appear and unstick the wrong element.
- The sticky row uses `marginHorizontal: -20` against the container's padding so it spans
  the full width; without that, rows show through the gutters as they pass behind it.
- `/alerts` and `/news` return a **total** alongside the page. The tab read "Alerts 60"
  when 60 was the page size, not the count — anyone reading it would conclude the system
  found 60 anomalies rather than 2,522.
- Pagination is **keyset, not OFFSET**: `(ts, id) < (cursor_ts, cursor_id)`. Alerts arrive
  continuously, so an offset-based page 2 skips or repeats rows whenever something lands
  between requests. The id in the tuple matters — alerts share a timestamp routinely, and
  `ts <` alone would drop every row from the boundary second.
- The news cursor coalesces `published_at` to epoch on both sides. It is nullable, and a
  NULL anywhere in a tuple comparison makes the whole predicate NULL, which returns an
  empty page rather than the next one.
- Paged lists do not poll. Polling replaces the data, which would discard every page the
  reader had loaded and jump them to the top; the two behaviours cannot share one list.
  Pull-to-refresh is the explicit version. The notification watcher keeps its own small
  poll, since it only needs the newest row.
- Tab counts are abbreviated (2,522 -> "2.5k") and the tab row wraps. Showing the real
  total pushed the fifth tab clean off the right edge — not clipped, unreachable.
- `python -m tools.check_api` hits every endpoint. It exists because adding cursor
  parameters to the shared ALERTS and NEWS queries broke `/summary` for every symbol and
  nothing noticed: the queries gained two parameters, the summary's call site did not, and
  the app's "Building the summary…" placeholder made a 500 look like work in progress.
  Endpoints that reuse one another's queries are exactly what a targeted test misses.
- Loading text names what it is doing and shows the error when there is one. A placeholder
  that implies progress will hide a broken endpoint for as long as nobody reads the log.
- The tab row and the filter chips sit behind `CollapsibleBar`, which still states the
  current choice while collapsed. Hiding the controls is reasonable; hiding *what is
  selected* is not — a list filtered to High alerts with nothing on screen saying so
  misleads the reader about their own data.
- `Collapsible` animates with `Animated`, not `LayoutAnimation`: the latter is not reliably
  supported under the New Architecture, and silently doing nothing is a worse failure than
  a few lines of explicit animation.
- The price column has a fixed width so the sparklines form a straight line down the page;
  sized to its text, "Rs 199.00" and "Rs 11,482.00" put the chart in different places on
  each row.
- The watchlist lives in the `symbols` table, not `config/watchlist.yaml`. The YAML is kept
  as a **seed**: `common/symbols.seed_from_yaml()` inserts anything missing on first use,
  so a fresh database still comes up with the original fifteen.
- `history_status` splits the consumers. The producer asks for `ready_only=True`, because a
  symbol added a moment ago has no Parquet file and replaying it would only print
  "no history" every pass. The news fetcher takes every enabled symbol immediately, since
  headlines need no price history.
- `failed` symbols are excluded from both by default but still returned by `/symbols`. A
  pending symbol deserves optimism; a failed one is usually a ticker that does not exist,
  and leaving it in costs a Google News query every fifteen minutes forever.
- `POST /symbols` creates the row as `pending` and downloads history in a background task.
  Yahoo can take several seconds and a request that blocks on it looks broken; the client
  polls `/symbols` and watches the status turn `ready` or `failed`.
- There is **no delete endpoint**. Removing a symbol means deciding what happens to its
  bars, alerts, forecasts and headlines, and that is a bigger question than adding one.
  `NOTAREALCO`, used to test the failure path, was removed with SQL.
- Stocks are found with `/symbols/search`, which asks Yahoo. Requiring the exact NSE ticker
  was a dead end for anyone who did not already know it: "TATA POWER" was rejected for the
  space while the real symbol, TATAPOWER, appeared nowhere on screen.
- Search results are deduplicated by **our** symbol, not Yahoo's. TATAPOWER.NS and
  TATAPOWER.BO are the same company on two exchanges and both store as TATAPOWER, so
  offering both invites the user to pick one and be told it already exists.
- The app reads FastAPI errors from both shapes it uses. An HTTPException puts a string in
  `detail`; a 422 puts an array of objects there, and interpolating that array rendered
  "[object Object]" on screen.
- **Backfill is a batch write, not a Kafka replay** (`ingestion/backfill.py`). The streaming
  job carries a watermark, so once it has seen today's bars it discards anything older as
  late data — right for a live stream, fatal for a backfill, since a newly added symbol's
  history is weeks old by definition. Publishing it to the topic looked like it worked (the
  messages were accepted) and then silently produced nothing. Live bars still flow through
  Kafka and Spark; only the initial catch-up is batched.
- `common/indicators.py` holds the pandas indicator code, imported by both the Spark job
  and the batch backfill. The Spark module pins JAVA_HOME and loads a JVM at import, which
  is too steep for an API worker that only wants a moving average — and the two paths must
  agree exactly, or a symbol backfilled today and streamed tomorrow would not join up.
- Keep every component in its simplest working form first; cut nice-to-haves before evaluation.

## Measured: what the off-topic headlines were doing to sentiment
Flagging the 224 off-topic rows (9 Nov) moved the per-symbol average polarity enough to
change the sign for three symbols — the worst possible error for a study that correlates
sentiment *direction* against price *direction*:

| symbol | relevant / all | clean | contaminated | shift |
|---|---|---|---|---|
| LT | 3 / 21 | +0.072 | +0.324 | -0.252 |
| AXISBANK | 18 / 70 | **+0.217** | **-0.021** | +0.238 |
| TCS | 16 / 29 | +0.408 | +0.217 | +0.191 |
| INFY | 13 / 23 | **-0.007** | **+0.167** | -0.174 |
| ITC | 6 / 22 | **-0.069** | **+0.064** | -0.133 |
| SUNPHARMA | 0 / 8 | (none) | +0.346 | — |

SUNPHARMA is the clearest case: all eight of its stored headlines were off topic, so its
+0.346 was composed entirely of text about other companies. Worth quoting in the report as
the reason the relevance filter exists.

## Measured: does the forecast beat its baselines?
Day 7, on 36,310 windows of 5-minute bars (60 trading days, 15 symbols), predicting
direction 3 bars (15 min) ahead. Test set is the last 9 trading days, 5,041 windows.

| model | test accuracy | AUC | predicts UP |
|---|---|---|---|
| majority class (DOWN) | 51.10% | — | 0.0% |
| repeat last move | 49.10% | 0.488 | 47.3% |
| logistic regression | 50.39% | 0.511 | 35.8% |
| **LSTM** (5,153 params) | **51.83%** | **0.517** | 52.5% |

The LSTM is top of the table, but comparing accuracies is the wrong test: all four are
scored on the same windows, so the comparison is paired. McNemar, exact:

| LSTM vs | wins | losses | p | verdict |
|---|---|---|---|---|
| majority (DOWN) | 1341 | 1304 | 0.484 | **not significant** |
| repeat last move | 1822 | 1684 | 0.021 | significant |
| logistic regression | 866 | 793 | 0.077 | not significant |

**The honest reading: the LSTM beats the naive momentum baseline, and is not
distinguishable from simply always predicting DOWN.** Its 0.73-point edge over the
majority class is roughly one standard error on this sample. AUC 0.517 is barely above
chance. This is the expected result — 15-minute direction from price history alone is
close to a coin flip, and a model that claimed otherwise on this data would be
suspicious rather than impressive.

Consequences for Day 8: the outlook label must not present the forecast as more than it
is, and the app should show it with its measured accuracy beside it rather than as a bare
UP/DOWN. Adding sentiment as a feature is the obvious next experiment if time allows.

## Measured: live pipeline latency (Day 12)

Live run on 11 Nov 2026, a full NSE session, 1-minute bars from 20 symbols — the 19 NSE
names plus AIRTAC (1590.TW), whose Taipei session overlaps ours. Reproduce with
`python -m tools.latency_report --date 2026-11-11`.

Full-session figures, 09:15 to 15:31, over 1,995 steady-state bars:

| leg | p50 | p95 |
|---|---|---|
| bar closes -> producer sends it | 83.2 s | — |
| producer -> Spark has processed it | 195.6 s | 201.2 s |
| Spark -> row committed in Postgres | ~0 s | — |
| **end to end, bar close -> readable** | **280.5 s** | **310.4 s** |
| bar close -> alert written | 280.7 s | 310.6 s |

Availability over the same session: **69.9% — down 113 of 376 minutes, across 6 gaps.**
That number is reported beside the latency, not folded into it, and the reason is the
most useful thing this exercise produced.

**Latency and downtime are different measurements, and mixing them destroys both.** The
first version of this report quoted a pipeline p95 of 1,003 s. That was not a slow
pipeline: the steady-state lag never leaves a 195.6-201.2 s band, a six-second spread
across a whole session. The p95 was four short outages being averaged in as though the
job had been running slowly, which simultaneously overstated the latency by a factor of
five and hid the outages completely. `tools/latency_report.py` now finds outages from
gaps in `processed_at` — the job commits a batch every trigger interval, so a long gap
between batch commits is the job being absent — and excludes the bars that waited on a
stopped job. A bar belongs to the outage when it already existed before the job came back
and was only processed once it did, which also catches the backlog draining over the
batches that follow.

**What the 30% of downtime was.** Four of the six gaps are restarts during the day's
debugging, including the `write_batch` import bug. The other two are the machine
sleeping. Worth stating plainly in the report: it measures how the pipeline was operated
on a laptop during development, not how it would behave supervised.

**Why a run ends, and why the obvious answer was wrong twice.** A dying run leaves
`RpcEndpointNotFoundException: Cannot find endpoint: spark://CoarseGrainedScheduler@...`
repeating every heartbeat, which invites two wrong diagnoses in turn. It is not the
address in the message — that is only what the endpoint was called, and pinning
`SPARK_LOCAL_IP` to loopback changed the name and nothing else. Nor is the error itself a
failure: `local[*]` runs `LocalSchedulerBackend` and never had a `CoarseGrainedScheduler`
endpoint, so the lookup cannot succeed, and Spark logs it as `Ignoring error` and carries
on committing batches. It is a symptom, printed once per heartbeat, of the in-process
executor having been marked lost earlier.

What marks it lost is the heartbeat timing out, and there are two ways to get there.

The lesser one is `foreachBatch`. All of its work — `toPandas()`, the indicator pass,
Isolation Forest scoring — runs on the driver in a single Python thread, and the first
batch after a restart drains the entire Kafka backlog in one go. A 927-bar catch-up batch
held the driver past the 120 s default by two seconds. `spark.network.timeout` is raised
to 600 s to give that batch room.

The one that actually ends runs is the machine suspending. The JVM's clock freezes with
it, so on wake the heartbeat is stale by more *running* time than any timeout covers — one
run came back 1,955 s stale against the raised 600 s limit, having slept through a closed
lid. Raising the timeout cannot fix this and `caffeinate` cannot prevent it: the machine
sleeps on a closed lid whatever assertions are held, and `caffeinate -s` only covers AC
power. After the executor is lost the job limps on, still committing batches, until the
executor gives up — 60 missed heartbeats later — and exits, taking the JVM with it.

So the pipeline is supervised rather than defended. `tools/run_live.sh` notices the exit
and starts the job again, which is safe and lossless for the reason the design already
guaranteed: Kafka retains the ticks, the checkpoint remembers the offsets, and the upsert
makes reprocessing idempotent. Every restart recorded here caught up from its checkpoint
with no gap in `price_bars`. That turns the session's 30% downtime into the few seconds a
restart takes, without pretending a laptop will stay awake.

**The first poll is excluded.** A live run's first poll fetches everything the session has
produced so far — here 2,665 bars, already 73 minutes old when sent. Averaging those in
would describe the catch-up, not the pipeline. `tools/latency_report.py` splits them out
by whether the producer sent a bar within three minutes of its own event time.

**The middle leg is almost all watermark.** `--watermark-minutes 2` holds a window open
for late data, and a 1-minute window cannot be emitted until event time has advanced two
minutes past its end. At 1x that is two minutes of wall clock, and it accounts for most
of the 195.6 s. It is a tolerance-for-latency dial, not a cost of the architecture.

**It is not comparable to the replay figure, and the difference is the point.** Day 3-4
measured 14-24 s end to end at 60x replay. That is the same watermark costing two
*seconds* of wall clock instead of two minutes, because replay compresses market time.
Quoting the replay number as the system's live latency would overstate it by an order of
magnitude. The replay figure measures throughput; this one measures latency.

The first leg — 83.2 s from bar close to the producer sending it — belongs to the data
source, not the pipeline: yfinance publishes a bar some time after it closes, the poll
runs every 60 s, and the producer deliberately skips the bar still forming. No tuning
here removes it, and a paid real-time feed is the only thing that would.

## Measured: why sentiment cannot be added as a forecast feature

The obvious next experiment after Day 7 was to feed FinBERT polarity into the LSTM as a
feature and re-test. The data does not support it, and the reason is worth recording
because it is a property of the source rather than a gap that more effort would close.

Of 711 usable headlines — scored by FinBERT and passing the relevance filter — 710 were
collected on seven calendar days, in three clusters:

| dates | headlines |
|---|---|
| 16-18 Oct 2026 | 266 |
| 8-11 Nov 2026 | 444 |
| 23 Apr 2024 | 1 |

That is not what the market did; it is when the fetcher happened to be running. Google
News RSS returns only current headlines, so there is no way to collect the history
retrospectively — a day not fetched is a day lost for good.

Against 75 trading days of 5-minute bars, each symbol therefore carries news on **2 to 7
distinct days**, and HDFCBANK, the best covered, has 97 headlines spread over six. A
sentiment feature would be absent or stale for roughly 95% of training windows, and the
held-out period (29 Oct - 10 Nov) draws essentially all of its 374 headlines from two
days at its very end.

A model trained on that would not be learning whether sentiment predicts direction. It
would be learning what happened on 9 and 10 November, and the test accuracy would turn on
those two days. The number would look like a result and would not be one, which is worse
than not running the experiment.

What the data does support is the narrower question, on the days where coverage exists:
whether per-symbol average polarity correlates with that day's return across the 19
symbols. Small n, stated plainly, and honest about being a cross-section rather than a
forecast.

The architectural lesson belongs in the report either way: a sentiment pipeline needs its
news archive collected from the start, in parallel with prices, or the two can never be
joined over a usable span. Nothing downstream can repair it.

## Measured: re-evaluating on more data, and a baseline trap

The Day 7 figures came from 15 symbols over 60 trading days. There are now 19 symbols and
75 days, so the identical configuration was re-run on the larger set — same seed, same
architecture, same horizon, only more data — writing to `models/forecast_lstm_19sym.pt`
so the recorded model and its numbers stayed intact.

58,356 windows, up from 36,310. Test set 9,194 windows over 15 days (24 Oct - 10 Nov).

| model | 15 symbols | 19 symbols |
|---|---|---|
| majority class (from train: DOWN) | 51.10% | **46.14%** |
| repeat last move | 49.10% | 48.62% |
| logistic regression | 50.39% | 48.61% |
| LSTM | 51.83% | 51.71% |
| LSTM AUC | 0.5167 | 0.5245 |

And McNemar, which on the first run said the LSTM was indistinguishable from always
predicting DOWN:

| LSTM vs | 15 symbols | 19 symbols |
|---|---|---|
| majority (DOWN) | p = 0.484, **ns** | p < 0.001, **significant** |
| repeat last move | p = 0.021, significant | p < 0.001, significant |
| logistic regression | p = 0.077, ns | p < 0.001, significant |

**This is not the model improving, and reporting it as such would be wrong.** The LSTM
went from 51.83% to 51.71% — unchanged within noise. What changed is its opponent. The
majority-class baseline is fixed from the training set, where DOWN leads, but the new test
window was an up period: 53.86% of its windows are UP, against 48.90% before. Always
predicting DOWN therefore collapsed from 51.10% to 46.14%, and the LSTM "beat" it by
standing still.

The check that settles it: on this test window a constant **UP** predictor scores 53.86%,
and the LSTM scores 51.71%. The model is beaten by the best constant predictor available.
Its three new "significant" results measure a baseline failing, not skill.

AUC is the number to trust across the two runs, because it does not move with class
balance: 0.5167 then, 0.5245 now. Both are a hair above the 0.5 that means no information.

So the conclusion from Day 7 stands, and the larger sample strengthens rather than
overturns it. The 15-symbol figures remain the headline result; this run is a robustness
check, and `models/forecast_lstm_19sym.json` is kept as its evidence.

The methodological point is worth more to the report than the accuracy ever was: a
majority-class baseline is only meaningful while the class balance holds, and when a model
is near chance a drifting test period can manufacture significance in either direction.
Paired tests on identical windows and a balance-free metric are what keep the comparison
honest.

## Resolved: one Kafka topic carrying both bar intervals
`ticks` holds 1-minute and 5-minute messages. The contract had no interval field, so a
Spark job could not tell them apart and would aggregate whichever it read into its own
window width.

On 10 Nov the 1-minute job resumed from an old checkpoint while 65,807 5-minute messages
were still in the topic, and consumed them. Nothing was corrupted — but only because every
5-minute message had an event time at or before that job's watermark (16 Oct 09:45), so
append mode discarded them as late data. Verified: no 1-minute row before 8 Oct, and no
new 1-minute row with 5-minute spacing. That was luck from data ordering, not a safeguard.

Fixed the same day: every message now carries `interval_minutes`, and each Spark job
filters on it. Messages produced before the field existed have NULL and are skipped, which
is correct — they are historical replays already processed.

## Known gaps
- `download_history` **merges** each download with the existing Parquet rather than
  replacing it (concat, dedupe on `ts`), so refreshing extends the record instead of
  sliding a window over it. Confirmed on 10 Nov: after a refresh AXISBANK's 5-minute file
  still begins 23 Jul and now reaches 9 Nov, 75 trading days. A worry that the refresh
  would discard the evaluation's training window was unfounded — it is still there.
- The 1-minute record has a genuine gap, 17 Oct to 2 Nov. yfinance serves 1-minute bars
  for seven days only, and nothing ran between 18 Oct and 10 Nov, so those days were never
  captured and cannot be recovered. The 5-minute record is continuous.
- **The recorded evaluation figures describe a smaller dataset than the one now live.**
  The anomaly tables (873 alerts from 1,654 candidates), the news relevance measurement and
  the forecast baselines were all computed on the original fifteen symbols with data to
  16 Oct. After the 10 Nov refresh the database holds 19 symbols with data to 9 Nov:

  | | recorded | live after refresh |
  |---|---|---|
  | symbols | 15 | 19 |
  | 1m bars | 33,551 | 85,991 |
  | 5m bars | 65,792 | 100,065 |
  | alerts | 873 | 2,522 (414 high, 848 medium, 1,260 low) |
  | forecasts | 40,112 | 60,952 |

  Quote the recorded figures with the dataset stated, or re-run the measurements against
  the current data. The models themselves were not retrained, so the forecast's 51.83%
  still describes its own held-out test set.
- The producer reads the watchlist once at startup, so a newly added symbol only joins the
  *live* stream on its next restart. Its history is backfilled immediately, so this is
  invisible until a live market-hours run.
- Remote push is not built. Local notifications cover the in-app case (see above); what is
  missing is delivery while the app is closed, which needs a Firebase project,
  `google-services.json`, a device-token table and the API sending to Expo's push service.
  `alerts.notified_at` stays NULL either way — nothing writes it yet.
- SUNPHARMA has no on-topic headlines at all in the stored set, and ITC and LT only a
  handful, so their sentiment series are too thin to correlate yet. More fetching days,
  not a code change, is what that needs.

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
| 4 (22 Oct) | Minimal FastAPI + RN screen showing prices (end-to-end) | **Done** — live on simulator 19 Oct; re-verified on a physical A35 over USB, 9 Nov |
| 5 (23 Oct) | Isolation Forest training script (`ml/train_anomaly.py`) | **Done** — fitted on 21,980 bars (8-14 Oct), holdout 5,484; cut-points 0.5/2/5% |
| 6 (24 Oct) | Anomaly scoring in Spark + push alerts; FinBERT job | **Mostly done** — scoring live in `foreachBatch` (873 alerts backfilled, streaming matches recompute exactly); FinBERT scored all 491 headlines. Push still TODO |
| 7 (25 Oct) | LSTM training + baselines | **Done** — 36,310 windows, 60 days of 5m bars; LSTM 51.83% vs 51.10% majority, not significant (McNemar p=0.48). Measured, see above |
| 8 (26 Oct) | LSTM inference in pipeline; outlook label | **Done** — 65,792 5m bars ingested, 40,112 forecasts; live scoring in `foreachBatch` verified; `/forecasts` + `/outlook`; Outlook tab and symbol card on the A35 |
| 9 (27 Oct) | Full FastAPI (REST + WebSocket) | **REST done** — `/alerts`, `/news`, `/alerts/summary`, `/sentiment/summary`, with severity / label / symbol filters. WebSocket still TODO; app polls |
| 10-11 (28-29 Oct) | Full RN app | **Partly done** — tabs with filters, sorting, alert badges, pull-to-refresh and hardware back; symbol detail with ranged SMA chart and alert markers; in-app article reader. Verified on the A35. Forecast and outlook need the LSTM; push TODO |
| 12 (30 Oct) | Live market-day run, latency logging | **Done** — full NSE session on 11 Nov; 280.5 s end to end (p95 310.4 s), 69.9% uptime, measured and explained above. Found and fixed the reason live ingestion had never worked: `write_batch` referenced two names the module never imported, so the stream died on its first batch. Also fixed the report itself, which had been quoting outages as latency |
| 13-14 (31 Oct-1 Nov) | Evaluation, report, demo video | TODO |

Update the Status column as work completes.
