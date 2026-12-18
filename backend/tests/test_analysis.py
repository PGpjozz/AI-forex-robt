"""Regime tagging, multi-timeframe confluence, regime-filtered search, auto-tags."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.analysis.confluence import confluence
from app.analysis.indicators import adx, atr, rsi
from app.analysis.regime import _session, regime_at, regime_series
from app.data.loaders import synthetic_m1
from app.data.store import InMemoryCandleStore
from app.data.time_gate import TimeGate
from app.data.timeframes import Timeframe
from app.patterns.search import find_similar
from app.replay.engine import ReplayEngine
from app.replay.repository import InMemoryJournalRepo

UTC = timezone.utc
PAIR = "EURUSD"


def frame(closes, freq="1h", start="2023-01-02", wick=0.00003):
    c = np.asarray(closes, float)
    o = np.r_[c[0], c[:-1]]
    idx = pd.date_range(start, periods=len(c), freq=freq, tz="UTC")
    return pd.DataFrame({"open_time": idx, "open": o, "high": np.maximum(o, c) + wick,
                         "low": np.minimum(o, c) - wick, "close": c, "volume": 1.0,
                         "close_time": idx + pd.Timedelta(freq)})


def gate_with(df, tf):
    store = InMemoryCandleStore()
    store.upsert(PAIR, tf, df)
    return TimeGate(store)


def walk(n, drift_pips=0.0, sd_pips=2.0, seed=0):
    rng = np.random.default_rng(seed)
    return 1.1 + np.cumsum(rng.normal(drift_pips, sd_pips, n)) * 1e-4


# ---- indicators --------------------------------------------------------------------

def test_rsi_extremes_and_atr_constant_range():
    up = frame(1.1 + np.arange(100) * 1e-4)
    assert rsi(up["close"]).iloc[-1] == pytest.approx(100)
    down = frame(1.1 - np.arange(100) * 1e-4)
    assert rsi(down["close"]).iloc[-1] == pytest.approx(0, abs=1e-9)
    flat = frame(np.full(100, 1.1), wick=0.0005)
    assert atr(flat).iloc[-1] == pytest.approx(0.001)


def test_adx_high_in_trend_low_in_chop():
    trend = frame(walk(400, drift_pips=3, sd_pips=1))
    rng = np.random.default_rng(4)
    x = np.zeros(400)
    for i in range(1, 400):
        x[i] = 0.5 * x[i - 1] + rng.normal(0, 2)       # mean-reverting chop
    chop = frame(1.1 + x * 1e-4)
    assert adx(trend).iloc[-1] > 40
    assert adx(chop).iloc[-1] < 20


# ---- regime ------------------------------------------------------------------------

@pytest.mark.parametrize("drift,expected", [(3, "trend_up"), (-3, "trend_down")])
def test_trend_tags(drift, expected):
    df = regime_series(frame(walk(600, drift_pips=drift, sd_pips=1.5)))
    assert df["trend"].iloc[-1] == expected


def test_range_tag_on_mean_reverting_series():
    rng = np.random.default_rng(4)
    x = np.zeros(600)
    for i in range(1, 600):
        x[i] = 0.7 * x[i - 1] + rng.normal(0, 2)
    assert regime_series(frame(1.1 + x * 1e-4))["trend"].iloc[-1] == "range"


def test_volatility_jump_is_high():
    calm = walk(700, sd_pips=1, seed=1)
    wild = calm[-1] + np.cumsum(np.random.default_rng(2).normal(0, 6, 60)) * 1e-4
    df = regime_series(frame(np.r_[calm, wild]))
    assert df["vol"].iloc[-1] == "high" and df["vol_rank"].iloc[-1] >= 0.9
    calm_tags = df["vol"].iloc[200:690].value_counts(normalize=True)
    assert set(calm_tags.index) == {"low", "normal", "high"}  # calm stretch spreads across all three


def test_warmup_has_no_tags():
    df = regime_series(frame(walk(300)))
    assert all(v is None for v in df["trend"].iloc[:100])   # real None, not NaN
    assert all(v is None for v in df["vol"].iloc[:100])
    assert df["trend"].iloc[150] is not None


def test_search_during_warmup_is_json_safe():
    import json
    df = frame(walk(160)).drop(columns="close_time")
    r = find_similar(gate_with(df, Timeframe.H1), df.open_time.iloc[-1].to_pydatetime()
                     + timedelta(hours=1), PAIR, "H1", window=12, horizon=4, k=5)
    text = json.dumps(r.to_dict(), default=str, allow_nan=False)  # raises on NaN
    assert "nan" not in text.lower()


def test_regime_series_is_causal():
    """Values for bar i must be identical whether or not later bars exist."""
    df = frame(walk(1500, seed=9))
    full = regime_series(df)
    for cut in (300, 800, 1499):
        part = regime_series(df.iloc[:cut])
        pd.testing.assert_frame_equal(full.iloc[:cut].reset_index(drop=True),
                                      part.reset_index(drop=True))


def test_sessions():
    assert [_session(h) for h in (2, 8, 13, 18, 22)] == ["asia", "london", "overlap", "new_york", "off"]


def test_regime_at_ignores_future():
    m1 = synthetic_m1("2024-01-01", days=40, seed=3)
    as_of = datetime(2024, 1, 31, 14, 23, tzinfo=UTC)
    a = regime_at(gate_with(m1, Timeframe.M1), as_of, PAIR, "H1")
    b = regime_at(gate_with(m1[m1.open_time < as_of], Timeframe.M1), as_of, PAIR, "H1")
    assert a == b and a["session"] == "overlap"
    assert regime_at(gate_with(m1, Timeframe.M1), as_of, PAIR, "D1")["session"] is None


# ---- confluence --------------------------------------------------------------------

@pytest.mark.parametrize("drift,bias", [(0.25, "bullish"), (-0.25, "bearish")])
def test_confluence_aligned_trend(drift, bias):
    m1 = frame(walk(60 * 24 * 90, drift_pips=drift, sd_pips=0.6, seed=5), freq="1min")
    g = gate_with(m1, Timeframe.M1)
    as_of = m1.close_time.iloc[-1].to_pydatetime()
    r = confluence(g, as_of, PAIR)
    assert bias in r["bias"]
    assert all(bias in v["bias"] for v in r["timeframes"])
    assert r["agreement"] == 1.0 and "aligned" in r["summary"]


def test_confluence_flags_missing_timeframes_and_ignores_future():
    m1 = synthetic_m1("2024-01-01", days=20, seed=8)          # too short for 60 D1 candles
    as_of = datetime(2024, 1, 19, 10, 7, tzinfo=UTC)
    a = confluence(gate_with(m1, Timeframe.M1), as_of, PAIR, with_patterns=True)
    b = confluence(gate_with(m1[m1.open_time < as_of], Timeframe.M1), as_of, PAIR, with_patterns=True)
    assert a == b
    d1 = next(v for v in a["timeframes"] if v["timeframe"] == "D1")
    assert d1["available"] is False
    assert 0.05 <= a["pattern_p_up"] <= 0.95


# ---- regime-aware search + auto tags -----------------------------------------------

def test_regime_filter_only_uses_same_regime_history():
    df = frame(np.r_[walk(3000, drift_pips=1.5, sd_pips=2, seed=1),
                     walk(3000, sd_pips=2, seed=2) - 0.02 + 0.045])
    df = df.drop(columns="close_time")
    g = gate_with(df, Timeframe.H1)
    as_of = df.open_time.iloc[-1].to_pydatetime() + timedelta(hours=1)
    plain = find_similar(g, as_of, PAIR, "H1", window=24, horizon=8, k=20)
    filt = find_similar(g, as_of, PAIR, "H1", window=24, horizon=8, k=20, regime_filter=True)
    assert filt.regime["filtered"] is True
    assert filt.candidates_searched < plain.candidates_searched
    assert all(m.regime_trend == filt.regime["trend"] and m.regime_vol == filt.regime["vol"]
               for m in filt.matches)
    assert filt.baseline["count"] == filt.candidates_searched


def test_predictions_get_regime_tags():
    m1 = synthetic_m1("2024-01-01", days=20, seed=2)
    eng = ReplayEngine(gate_with(m1, Timeframe.M1), InMemoryJournalRepo())
    s = eng.create_session(PAIR, datetime(2024, 1, 16, 9, tzinfo=UTC),
                           datetime(2024, 1, 18, tzinfo=UTC), "H1")
    p = eng.predict(s.id, "H1", 4, 0.6, tags=["my_setup"])
    assert p.tags[0] == "my_setup"
    assert any(t.startswith("regime:") for t in p.tags)
    assert any(t.startswith("vol:") for t in p.tags)
    assert "session:london" in p.tags


def test_api_regime_and_confluence_in_replay():
    from app.api import replay as replay_api
    from app.main import app

    m1 = synthetic_m1("2024-01-01", days=20, seed=2)
    replay_api.set_engine(ReplayEngine(gate_with(m1, Timeframe.M1), InMemoryJournalRepo()))
    c = TestClient(app)
    s = c.post("/replay/sessions", json={"pair": PAIR, "start": "2024-01-16T09:00:00Z",
                                          "end": "2024-01-18T00:00:00Z"}).json()
    r = c.get(f"/replay/sessions/{s['id']}/regime?timeframe=H1").json()
    assert r["trend"] in ("trend_up", "trend_down", "range", "transition")
    cf = c.get(f"/replay/sessions/{s['id']}/confluence?timeframes=M15&timeframes=H1").json()
    assert [v["timeframe"] for v in cf["timeframes"]] == ["M15", "H1"]
    pt = c.get(f"/replay/sessions/{s['id']}/patterns?window=24&horizon=6&regime_filter=true").json()
    assert pt["regime"]["filtered"] in (True, False)
