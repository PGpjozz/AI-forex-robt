"""Raw candle storage.

IMPORTANT: nothing outside app/data/time_gate.py may import from this module.
Stores return raw rows with no time protection; the time gate is the only
sanctioned way to read market data (see tests/test_architecture.py).
"""
from __future__ import annotations

from datetime import datetime
from typing import Iterable, Protocol

import pandas as pd

from .timeframes import Timeframe

COLUMNS = ["open_time", "open", "high", "low", "close", "volume"]


class CandleStore(Protocol):
    def pairs(self) -> list[str]: ...

    def data_range(self, pair: str) -> tuple[datetime, datetime] | None:
        """(first open_time, last open_time) over all stored timeframes."""
        ...

    def stored_timeframes(self, pair: str) -> list[Timeframe]: ...

    def fetch(
        self, pair: str, timeframe: Timeframe, start: datetime, end: datetime
    ) -> pd.DataFrame:
        """Rows with start <= open_time < end, sorted by open_time."""
        ...

    def upsert(self, pair: str, timeframe: Timeframe, df: pd.DataFrame) -> int: ...


def _empty() -> pd.DataFrame:
    df = pd.DataFrame(columns=COLUMNS)
    df["open_time"] = pd.to_datetime(df["open_time"], utc=True)
    return df


class InMemoryCandleStore:
    """Used by tests and quick experiments. Same contract as the Postgres store."""

    def __init__(self) -> None:
        self._data: dict[tuple[str, Timeframe], pd.DataFrame] = {}

    def pairs(self) -> list[str]:
        return sorted({p for (p, _) in self._data})

    def data_range(self, pair):
        frames = [df for (p, _), df in self._data.items() if p == pair and not df.empty]
        if not frames:
            return None
        return (min(f["open_time"].iloc[0] for f in frames).to_pydatetime(),
                max(f["open_time"].iloc[-1] for f in frames).to_pydatetime())

    def stored_timeframes(self, pair: str) -> list[Timeframe]:
        return sorted({tf for (p, tf) in self._data if p == pair}, key=lambda t: t.delta)

    def fetch(self, pair, timeframe, start, end):
        df = self._data.get((pair, timeframe))
        if df is None:
            return _empty()
        mask = (df["open_time"] >= start) & (df["open_time"] < end)
        return df.loc[mask].reset_index(drop=True).copy()

    def upsert(self, pair, timeframe, df):
        df = df[COLUMNS].copy()
        df["open_time"] = pd.to_datetime(df["open_time"], utc=True)
        existing = self._data.get((pair, timeframe))
        if existing is not None:
            df = pd.concat([existing, df]).drop_duplicates("open_time", keep="last")
        self._data[(pair, timeframe)] = df.sort_values("open_time").reset_index(drop=True)
        return len(df)


class PostgresCandleStore:
    """TimescaleDB-backed store. Schema lives in sql/001_schema.sql."""

    def __init__(self, dsn: str) -> None:
        import psycopg  # imported lazily so tests don't need a database driver

        self._psycopg = psycopg
        self._dsn = dsn

    def _connect(self):
        return self._psycopg.connect(self._dsn)

    def pairs(self) -> list[str]:
        with self._connect() as conn:
            return [r[0] for r in conn.execute("SELECT DISTINCT pair FROM candles ORDER BY pair")]

    def data_range(self, pair):
        with self._connect() as conn:
            r = conn.execute("SELECT min(open_time), max(open_time) FROM candles WHERE pair = %s",
                             (pair,)).fetchone()
        return None if r is None or r[0] is None else (r[0], r[1])

    def stored_timeframes(self, pair: str) -> list[Timeframe]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT timeframe FROM candles WHERE pair = %s", (pair,)
            ).fetchall()
        return sorted((Timeframe(r[0]) for r in rows), key=lambda t: t.delta)

    def fetch(self, pair, timeframe, start, end):
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT open_time, open, high, low, close, volume
                FROM candles
                WHERE pair = %s AND timeframe = %s
                  AND open_time >= %s AND open_time < %s
                ORDER BY open_time
                """,
                (pair, timeframe.value, start, end),
            ).fetchall()
        if not rows:
            return _empty()
        df = pd.DataFrame(rows, columns=COLUMNS)
        df["open_time"] = pd.to_datetime(df["open_time"], utc=True)
        return df

    def upsert(self, pair, timeframe, df):
        records: Iterable[tuple] = (
            (pair, timeframe.value, r.open_time.to_pydatetime(),
             float(r.open), float(r.high), float(r.low), float(r.close), float(r.volume))
            for r in df[COLUMNS].itertuples(index=False)
        )
        with self._connect() as conn, conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO candles (pair, timeframe, open_time, open, high, low, close, volume)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (pair, timeframe, open_time) DO UPDATE SET
                  open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low,
                  close = EXCLUDED.close, volume = EXCLUDED.volume
                """,
                list(records),
            )
            count = cur.rowcount
        return count
