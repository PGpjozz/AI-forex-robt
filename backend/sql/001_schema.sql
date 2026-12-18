CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TABLE IF NOT EXISTS candles (
    pair       TEXT             NOT NULL,
    timeframe  TEXT             NOT NULL,
    open_time  TIMESTAMPTZ      NOT NULL,
    open       DOUBLE PRECISION NOT NULL,
    high       DOUBLE PRECISION NOT NULL,
    low        DOUBLE PRECISION NOT NULL,
    close      DOUBLE PRECISION NOT NULL,
    volume     DOUBLE PRECISION NOT NULL DEFAULT 0,
    PRIMARY KEY (pair, timeframe, open_time)
);

SELECT create_hypertable('candles', 'open_time', if_not_exists => TRUE,
                         chunk_time_interval => INTERVAL '30 days');

ALTER TABLE candles SET (timescaledb.compress,
                         timescaledb.compress_segmentby = 'pair, timeframe');
SELECT add_compression_policy('candles', INTERVAL '90 days', if_not_exists => TRUE);
