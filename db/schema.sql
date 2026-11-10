-- Runs automatically the first time the postgres container starts.

-- The watchlist. config/watchlist.yaml is the seed, not the source of truth: symbols can
-- be added at runtime, and a symbol added through the API has no Parquet history until
-- the download finishes, which is what history_status tracks. The producer only replays
-- symbols marked ready; the news fetcher takes them as soon as they exist, since
-- headlines need no history.
CREATE TABLE IF NOT EXISTS symbols (
    symbol          TEXT PRIMARY KEY,
    yahoo           TEXT        NOT NULL,
    name            TEXT        NOT NULL,
    aliases         TEXT[]      NOT NULL DEFAULT '{}',
    exclude         TEXT[]      NOT NULL DEFAULT '{}',
    enabled         BOOLEAN     NOT NULL DEFAULT TRUE,
    history_status  TEXT        NOT NULL DEFAULT 'pending'
                    CHECK (history_status IN ('pending','ready','failed')),
    history_error   TEXT,
    history_at      TIMESTAMPTZ,
    added_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Aggregated bars written by the Spark job (Day 3). Latency columns support evaluation.
CREATE TABLE IF NOT EXISTS price_bars (
    symbol          TEXT        NOT NULL,
    ts              TIMESTAMPTZ NOT NULL,          -- bar start (event time, UTC)
    window_minutes  INT         NOT NULL DEFAULT 1,
    open            DOUBLE PRECISION,
    high            DOUBLE PRECISION,
    low             DOUBLE PRECISION,
    close           DOUBLE PRECISION,
    volume          BIGINT,
    sma_5           DOUBLE PRECISION,
    sma_20          DOUBLE PRECISION,
    vol_zscore      DOUBLE PRECISION,
    produced_at_ms  BIGINT,                         -- set by the producer
    processed_at    TIMESTAMPTZ,                    -- set by Spark
    inserted_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (symbol, window_minutes, ts)
);

-- Isolation Forest output (Day 6).
CREATE TABLE IF NOT EXISTS alerts (
    id          BIGSERIAL PRIMARY KEY,
    symbol      TEXT        NOT NULL,
    ts          TIMESTAMPTZ NOT NULL,
    score       DOUBLE PRECISION NOT NULL,
    severity    TEXT        NOT NULL CHECK (severity IN ('HIGH','MEDIUM','LOW')),
    reason      TEXT,
    features    JSONB,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    notified_at TIMESTAMPTZ,
    -- One alert per bar. Replaying the same offsets must rewrite the same row rather
    -- than pile up duplicates, the way the price_bars upsert does.
    UNIQUE (symbol, ts)
);
CREATE INDEX IF NOT EXISTS alerts_symbol_ts ON alerts (symbol, ts DESC);

-- Headlines from the news fetcher; FinBERT fills the sentiment columns (Day 6).
CREATE TABLE IF NOT EXISTS news (
    id               BIGSERIAL PRIMARY KEY,
    symbol           TEXT        NOT NULL,
    title            TEXT        NOT NULL,
    source           TEXT,
    url              TEXT        NOT NULL,
    url_hash         TEXT        NOT NULL,
    published_at     TIMESTAMPTZ,
    fetched_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    sentiment_label  TEXT CHECK (sentiment_label IN ('positive','negative','neutral')),
    sentiment_score  DOUBLE PRECISION,
    scored_at        TIMESTAMPTZ,
    -- Does the headline actually name this symbol's company? The fetcher only inserts
    -- rows that do, so new rows are TRUE; the column exists because the alias rules change
    -- and rows stored under older rules have to be re-judged without being destroyed.
    -- Google News is queried with when:1d, so a deleted headline can never be re-fetched,
    -- and the off-topic rows are themselves the evidence for the relevance measurement.
    relevant         BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (symbol, url_hash)
);
-- Analysis reads only relevant rows, so make that the cheap path.
CREATE INDEX IF NOT EXISTS news_relevant ON news (symbol, published_at DESC)
    WHERE relevant;
CREATE INDEX IF NOT EXISTS news_symbol_pub ON news (symbol, published_at DESC);
CREATE INDEX IF NOT EXISTS news_unscored ON news (id) WHERE sentiment_label IS NULL;

-- LSTM output (Day 8).
CREATE TABLE IF NOT EXISTS forecasts (
    symbol         TEXT        NOT NULL,
    ts             TIMESTAMPTZ NOT NULL,           -- bar the forecast was made from
    horizon_min    INT         NOT NULL DEFAULT 15,
    direction      TEXT        NOT NULL CHECK (direction IN ('UP','DOWN')),
    prob_up        DOUBLE PRECISION NOT NULL,
    model_version  TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (symbol, ts, horizon_min)
);
