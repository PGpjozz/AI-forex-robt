CREATE TABLE IF NOT EXISTS replay_sessions (
    id             TEXT PRIMARY KEY,
    pair           TEXT        NOT NULL,
    start_time     TIMESTAMPTZ NOT NULL,
    end_time       TIMESTAMPTZ NOT NULL,
    clock          TIMESTAMPTZ NOT NULL,
    step_timeframe TEXT        NOT NULL,
    name           TEXT        NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (clock >= start_time AND clock <= end_time)
);

CREATE TABLE IF NOT EXISTS predictions (
    id           TEXT PRIMARY KEY,
    session_id   TEXT        NOT NULL REFERENCES replay_sessions(id) ON DELETE CASCADE,
    pair         TEXT        NOT NULL,
    timeframe    TEXT        NOT NULL,
    made_at      TIMESTAMPTZ NOT NULL,
    entry_time   TIMESTAMPTZ NOT NULL,
    entry_price  DOUBLE PRECISION NOT NULL,
    resolve_at   TIMESTAMPTZ,              -- set when graded
    horizon_bars INTEGER     NOT NULL CHECK (horizon_bars >= 1),
    p_up         DOUBLE PRECISION NOT NULL CHECK (p_up BETWEEN 0.01 AND 0.99),
    target       DOUBLE PRECISION,
    stop         DOUBLE PRECISION,
    rationale    TEXT        NOT NULL DEFAULT '',
    tags         JSONB       NOT NULL DEFAULT '[]',
    status       TEXT        NOT NULL DEFAULT 'open',
    outcome      TEXT,
    exit_price   DOUBLE PRECISION,
    exit_time    TIMESTAMPTZ,
    went_up      BOOLEAN,
    return_pips  DOUBLE PRECISION,
    CHECK (entry_time <= made_at AND (resolve_at IS NULL OR resolve_at > entry_time))
);

CREATE INDEX IF NOT EXISTS predictions_session_idx ON predictions (session_id, made_at);
