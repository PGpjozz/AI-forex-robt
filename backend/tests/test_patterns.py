"""Pattern search: correct DTW, no lookahead, and it finds a real planted edge."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.data.loaders import synthetic_m1
from app.data.store import InMemoryCandleStore
from app.data.time_gate import TimeGate
from app.data.timeframes import Timeframe
from app.patterns.dtw import dtw_batch, dtw_reference, znorm
from app.patterns.search import find_similar

UTC = timezone.utc
PAIR = "EURUSD"


# ---- DTW ---------------------------------------------------------------------------

def test_dtw_batch_matches_reference():
    rng = np.random.default_rng(0)
    q = rng.normal(size=30)
    c = rng.normal(size=(12, 30))
    for band in (0, 3, 30):
        fast = dtw_batch(q, c, band)
        slow = [dtw_reference(q, row, band) for row in c]
        np.testing.assert_allclose(fast, slow, rtol=1e-10)


def test_dtw_tolerates_time_stretch_better_than_euclid():
    t = np.linspace(0, 2 * np.pi, 40)
    a = znorm(np.sin(t))
    b = znorm(np.sin(t * 1.08))  # same shape, slightly stretched
    assert dtw_batch(a, b[None, :], 4)[0] < np.sqrt(((a - b) ** 2).sum()) * 0.6
    assert dtw_batch(a, a[None, :], 4)[0] == pytest.approx(0)


# ---- helpers -----------------------------------------------------------------------

def h1_frame(closes, start="2023-01-02"):
    closes = np.asarray(closes)
    opens = np.concatenate([[closes[0]], closes[:-1]])
    idx = pd.date_range(start, periods=len(closes), freq="1h", tz="UTC")
    return pd.DataFrame({"open_time": idx, "open": opens,
                         "high": np.maximum(opens, closes) + 0.00002,
                         "low": np.minimum(opens, closes) - 0.00002,
                         "close": closes, "volume": 1.0})


def gate_with(df, tf=Timeframe.H1):
    store = InMemoryCandleStore()
    store.upsert(PAIR, tf, df)
    return TimeGate(store)


V = np.concatenate([np.linspace(0, -40, 13)[1:], np.linspace(-40, 0, 13)[1:]])  # 24-bar V, pips
RALLY = np.linspace(0, 60, 13)[1:]                                               # +60 pips / 12 bars


def planted_series(n=6000, plants=50, seed=3):
    rng = np.random.default_rng(seed)
    steps = rng.normal(0, 2.0, n)                    # random walk, ~2 pips per bar
    starts = np.arange(200, n - 400, (n - 600) // plants)[:plants]
    for s in starts:
        steps[s:s + 24] = np.diff(np.concatenate([[0], V])) + rng.normal(0, 0.3, 24)
        steps[s + 24:s + 36] = np.diff(np.concatenate([[0], RALLY])) + rng.normal(0, 0.3, 12)
    steps[-24:] = np.diff(np.concatenate([[0], V]))  # the query: a fresh V at the end
    return 1.1000 + np.cumsum(steps) * 0.0001


# ---- behaviour ---------------------------------------------------------------------

def test_finds_planted_pattern_and_its_edge():
    df = h1_frame(planted_series())
    as_of = df.open_time.iloc[-1].to_pydatetime() + timedelta(hours=1)
    r = find_similar(gate_with(df), as_of, PAIR, "H1", window=24, horizon=12, k=30)
    assert len(r.matches) == 30
    assert r.distribution["p_up"] >= 0.85
    assert r.distribution["edge_vs_baseline"] > 0.3
    assert r.distribution["median_pips"] > 30
    assert r.suggested_p_up < r.distribution["p_up"]       # shrunk towards baseline
    assert r.suggested_p_up > r.baseline["p_up"]


def test_random_walk_shows_no_clear_edge():
    rng = np.random.default_rng(11)
    df = h1_frame(1.1 + np.cumsum(rng.normal(0, 2, 6000)) * 0.0001)
    as_of = df.open_time.iloc[-1].to_pydatetime() + timedelta(hours=1)
    r = find_similar(gate_with(df), as_of, PAIR, "H1", window=24, horizon=12, k=30)
    lo, hi = r.distribution["p_up_ci95"]
    assert lo <= r.baseline["p_up"] <= hi
    assert any("no edge" in n for n in r.notes)


def test_matches_dont_overlap_each_other_or_the_query():
    df = h1_frame(planted_series())
    as_of = df.open_time.iloc[-1].to_pydatetime() + timedelta(hours=1)
    r = find_similar(gate_with(df), as_of, PAIR, "H1", window=24, horizon=12, k=30)
    query_start = as_of - timedelta(hours=24)
    ends = sorted(m.end_time for m in r.matches)
    assert all(b - a >= timedelta(hours=24) for a, b in zip(ends, ends[1:]))
    assert all(m.end_time + timedelta(hours=12) <= as_of for m in r.matches)
    assert all(m.end_time <= query_start for m in r.matches)
    assert all(len(m.path_pips) == 36 and m.path_pips[23] == 0 for m in r.matches)


@pytest.mark.parametrize("tf,window,horizon", [("H1", 24, 12), ("M15", 32, 8), ("H4", 12, 6)])
def test_future_data_never_changes_search(tf, window, horizon):
    m1 = synthetic_m1("2024-01-01", days=45, seed=5)
    full = gate_with(m1, Timeframe.M1)
    rng = np.random.default_rng(1)
    for _ in range(3):
        as_of = (m1.open_time.iloc[30_000] + timedelta(minutes=int(rng.integers(0, 15_000)))
                 ).to_pydatetime()
        trunc = gate_with(m1[m1.open_time < as_of], Timeframe.M1)
        a = find_similar(full, as_of, PAIR, tf, window=window, horizon=horizon, k=15)
        b = find_similar(trunc, as_of, PAIR, tf, window=window, horizon=horizon, k=15)
        assert a.to_dict() == b.to_dict()


def test_short_history_is_handled():
    df = h1_frame(1.1 + np.arange(30) * 0.0001)
    r = find_similar(gate_with(df), datetime(2023, 1, 3, 6, tzinfo=UTC), PAIR, "H1",
                     window=24, horizon=12)
    assert r.matches == [] and r.notes


def test_api_pattern_search_in_replay():
    from app.api import replay as replay_api
    from app.main import app
    from app.replay.engine import ReplayEngine
    from app.replay.repository import InMemoryJournalRepo

    df = h1_frame(planted_series())
    replay_api.set_engine(ReplayEngine(gate_with(df), InMemoryJournalRepo()))
    c = TestClient(app)
    end = df.open_time.iloc[-1] + pd.Timedelta(hours=1)
    s = c.post("/replay/sessions", json={"pair": PAIR, "start": (end - pd.Timedelta(hours=2)).isoformat(),
                                          "end": end.isoformat()}).json()
    c.post(f"/replay/sessions/{s['id']}/jump", json={"to": end.isoformat()})
    r = c.get(f"/replay/sessions/{s['id']}/patterns?window=24&horizon=12&k=20").json()
    assert len(r["matches"]) == 20 and r["distribution"]["p_up"] >= 0.8
    assert c.get(f"/replay/sessions/{s['id']}/patterns?window=2").status_code == 422
