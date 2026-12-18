"""The time gate: the ONLY way the rest of the app may read market data.

Hard rule (anti-lookahead): every feature, pattern search, model, replay step
and API endpoint gets candles through `get_data_as_of(timestamp, ...)`.
A candle is visible at time T only if it had fully CLOSED at or before T.
Higher-timeframe candles still forming at T are never returned.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from .store import CandleStore
from .timeframes import Timeframe

OUTPUT_COLUMNS = ["open_time", "close_time", "open", "high", "low", "close", "volume"]
_MAX_WINDOW_EXPANSIONS = 6


class LookaheadError(RuntimeError):
    """Raised if data from after the as-of time ever reaches a caller."""


class TimeGate:
    def __init__(self, store: CandleStore) -> None:
        self._store = store

    def get_data_as_of(
        self,
        timestamp: datetime,
        pair: str,
        timeframe: Timeframe | str,
        lookback: int = 500,
    ) -> pd.DataFrame:
        """Return up to `lookback` fully closed candles, newest last."""
        as_of = _require_utc(timestamp)
        tf = Timeframe(timeframe)
        if lookback < 1:
            raise ValueError("lookback must be >= 1")
        base = self._pick_base_timeframe(pair, tf)

        span = tf.delta * lookback * 1.5 + timedelta(days=4)  # room for weekend gaps
        result = _empty_output()
        for _ in range(_MAX_WINDOW_EXPANSIONS):
            # Align to a bucket boundary so the oldest bar isn't built from half its data.
            start = (as_of - span).floor(tf.pandas_freq)
            raw = self._store.fetch(pair, base, start, as_of)  # open_time < as_of
            if raw.empty:
                # Nothing in this window. If older data exists (stale feed, or as_of far past
                # the end of the data), widen the window to reach it; otherwise give up.
                rng = self._store.data_range(pair)
                if rng is None or pd.Timestamp(rng[0]) >= start:
                    break
                gap = as_of - pd.Timestamp(min(rng[1], as_of.to_pydatetime()))
                span = gap + tf.delta * lookback * 1.5 + timedelta(days=4)
                continue
            result = _closed_bars(raw, base, tf, as_of)
            if len(result) >= lookback:
                break
            span *= 2

        result = result.tail(lookback).reset_index(drop=True)
        _assert_no_lookahead(result, as_of)
        return result

    def ingest_target(self):
        """The underlying store, for WRITING new candles only (live sync, imports).
        Reads must still go through get_data_as_of()."""
        return self._store

    def catalog(self) -> list[dict]:
        """Which pairs exist and their date ranges. Metadata only — no prices."""
        out = []
        for pair in self._store.pairs():
            rng = self._store.data_range(pair)
            if rng:
                out.append({"pair": pair, "first": rng[0], "last": rng[1],
                            "timeframes": [t.value for t in self._store.stored_timeframes(pair)]})
        return out

    def _pick_base_timeframe(self, pair: str, tf: Timeframe) -> Timeframe:
        candidates = [b for b in self._store.stored_timeframes(pair) if b.divides(tf)]
        if not candidates:
            raise LookupError(f"No stored data for {pair} that can build {tf.value} candles")
        return max(candidates, key=lambda b: b.delta)  # coarsest usable = least work


def _require_utc(ts: datetime) -> pd.Timestamp:
    if ts.tzinfo is None:
        raise ValueError("as-of timestamps must be timezone-aware (UTC)")
    return pd.Timestamp(ts).tz_convert("UTC")


def _empty_output() -> pd.DataFrame:
    df = pd.DataFrame(columns=OUTPUT_COLUMNS)
    for col in ("open_time", "close_time"):
        df[col] = pd.to_datetime(df[col], utc=True)
    return df


def _closed_bars(raw: pd.DataFrame, base: Timeframe, tf: Timeframe, as_of) -> pd.DataFrame:
    if raw.empty:
        return _empty_output()
    raw = raw.copy()
    raw["close_time"] = raw["open_time"] + base.delta
    raw = raw[raw["close_time"] <= as_of]
    if raw.empty:
        return _empty_output()

    if base == tf:
        return raw[OUTPUT_COLUMNS].reset_index(drop=True)

    raw["bucket"] = raw["open_time"].dt.floor(tf.pandas_freq)
    agg = raw.groupby("bucket", sort=True).agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
    )
    agg = agg.reset_index().rename(columns={"bucket": "open_time"})
    agg["close_time"] = agg["open_time"] + tf.delta
    # Drop the bucket that is still forming at as_of.
    agg = agg[agg["close_time"] <= as_of]
    return agg[OUTPUT_COLUMNS].reset_index(drop=True)


def _assert_no_lookahead(df: pd.DataFrame, as_of) -> None:
    if not df.empty and df["close_time"].max() > as_of:
        raise LookaheadError(f"Candle closing after {as_of} leaked through the time gate")


# ---- Module-level access point -------------------------------------------------

_gate: TimeGate | None = None


def configure(store: CandleStore) -> None:
    global _gate
    _gate = TimeGate(store)


def get_data_as_of(
    timestamp: datetime, pair: str, timeframe: Timeframe | str, lookback: int = 500
) -> pd.DataFrame:
    if _gate is None:
        raise RuntimeError("Call app.data.time_gate.configure(store) at startup")
    return _gate.get_data_as_of(timestamp, pair, timeframe, lookback)


def current_gate() -> TimeGate:
    if _gate is None:
        raise RuntimeError("Call app.data.time_gate.configure(store) at startup")
    return _gate
