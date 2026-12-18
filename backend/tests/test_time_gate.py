"""The time gate must never return a candle that closed after the as-of time."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from app.data.loaders import synthetic_m1
from app.data.store import InMemoryCandleStore
from app.data.time_gate import TimeGate
from app.data.timeframes import Timeframe

UTC = timezone.utc
PAIR = "EURUSD"


@pytest.fixture(scope="module")
def m1():
    return synthetic_m1("2024-01-01", days=21)


@pytest.fixture(scope="module")
def gate(m1):
    store = InMemoryCandleStore()
    store.upsert(PAIR, Timeframe.M1, m1)
    return TimeGate(store)


def test_rejects_naive_timestamps(gate):
    with pytest.raises(ValueError):
        gate.get_data_as_of(datetime(2024, 1, 10, 12), PAIR, "H1")


def test_m1_bar_closing_exactly_at_as_of_is_included(gate):
    as_of = datetime(2024, 1, 10, 12, 0, tzinfo=UTC)
    df = gate.get_data_as_of(as_of, PAIR, "M1", lookback=5)
    assert df["close_time"].iloc[-1] == pd.Timestamp(as_of)
    assert df["open_time"].iloc[-1] == pd.Timestamp(as_of - timedelta(minutes=1))


def test_forming_h1_bar_is_excluded(gate):
    as_of = datetime(2024, 1, 10, 12, 37, tzinfo=UTC)  # 12:00 bar still forming
    df = gate.get_data_as_of(as_of, PAIR, "H1", lookback=10)
    assert df["open_time"].iloc[-1] == pd.Timestamp("2024-01-10 11:00", tz="UTC")
    assert (df["close_time"] <= pd.Timestamp(as_of)).all()


def test_forming_d1_bar_is_excluded(gate):
    as_of = datetime(2024, 1, 10, 23, 59, tzinfo=UTC)
    df = gate.get_data_as_of(as_of, PAIR, "D1", lookback=3)
    assert df["open_time"].iloc[-1] == pd.Timestamp("2024-01-09", tz="UTC")


def test_resampled_values_match_source(gate, m1):
    as_of = datetime(2024, 1, 10, 13, 0, tzinfo=UTC)
    bar = gate.get_data_as_of(as_of, PAIR, "H1", lookback=1).iloc[0]
    src = m1[(m1.open_time >= "2024-01-10 12:00Z") & (m1.open_time < "2024-01-10 13:00Z")]
    assert bar.open == src.open.iloc[0] and bar.close == src.close.iloc[-1]
    assert bar.high == src.high.max() and bar.low == src.low.min()
    assert bar.volume == src.volume.sum()


def test_lookback_count_spans_weekend(gate):
    as_of = datetime(2024, 1, 15, 3, 0, tzinfo=UTC)  # Monday, after a weekend gap
    df = gate.get_data_as_of(as_of, PAIR, "H1", lookback=200)
    assert len(df) == 200
    assert df["open_time"].is_monotonic_increasing


@pytest.mark.parametrize("tf", ["M1", "M5", "M15", "H1", "H4", "D1"])
def test_future_data_never_changes_the_past(m1, tf):
    """Core lookahead test: output at T must be identical whether or not the
    store holds data after T. If future rows could influence it, this fails."""
    rng = np.random.default_rng(42)
    full = InMemoryCandleStore(); full.upsert(PAIR, Timeframe.M1, m1)
    full_gate = TimeGate(full)
    lo, hi = m1.open_time.iloc[3000], m1.open_time.iloc[-3000]
    for _ in range(15):
        as_of = (lo + (hi - lo) * rng.random()).floor("1min").to_pydatetime()
        truncated = InMemoryCandleStore()
        truncated.upsert(PAIR, Timeframe.M1, m1[m1.open_time < as_of])
        a = full_gate.get_data_as_of(as_of, PAIR, tf, lookback=50)
        b = TimeGate(truncated).get_data_as_of(as_of, PAIR, tf, lookback=50)
        pd.testing.assert_frame_equal(a, b)
        assert (a["close_time"] <= pd.Timestamp(as_of)).all()


def test_uses_coarser_stored_data_when_available(m1):
    store = InMemoryCandleStore()
    store.upsert(PAIR, Timeframe.M1, m1)
    h1 = TimeGate(store).get_data_as_of(
        datetime(2024, 1, 12, tzinfo=UTC), PAIR, "H1", lookback=48)
    store.upsert(PAIR, Timeframe.H1, h1)
    assert TimeGate(store)._pick_base_timeframe(PAIR, Timeframe.H4) == Timeframe.H1


def test_unknown_pair_raises(gate):
    with pytest.raises(LookupError):
        gate.get_data_as_of(datetime(2024, 1, 10, tzinfo=UTC), "XAUUSD", "H1")


def test_catalog_lists_pairs_and_ranges(gate, m1):
    (entry,) = gate.catalog()
    assert entry["pair"] == PAIR and entry["timeframes"] == ["M1"]
    assert entry["first"] == m1.open_time.iloc[0] and entry["last"] == m1.open_time.iloc[-1]


def test_demo_market_correlations():
    from app.data.loaders import synthetic_market
    mk = synthetic_market(days=10)
    r = {p: np.log(df.close).diff() for p, df in mk.items()}
    assert np.corrcoef(r["EURUSD"][1:], r["GBPUSD"][1:])[0, 1] > 0.5
    assert np.corrcoef(r["EURUSD"][1:], r["USDCHF"][1:])[0, 1] < -0.5


def test_as_of_long_after_data_end_still_returns_last_bars(gate, m1):
    far = datetime(2026, 6, 1, tzinfo=UTC)
    df = gate.get_data_as_of(far, PAIR, "H1", lookback=24)
    assert len(df) == 24
    assert df["close_time"].iloc[-1] <= m1.open_time.iloc[-1] + pd.Timedelta(minutes=1)


def test_as_of_before_any_data_is_empty(gate):
    assert gate.get_data_as_of(datetime(2020, 1, 1, tzinfo=UTC), PAIR, "H1").empty
