"""Cross-pair correlation, exposure and calibration."""
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.analysis.correlation import correlation_report, currency_exposure
from app.data.store import InMemoryCandleStore
from app.data.time_gate import TimeGate
from app.data.timeframes import Timeframe
from app.replay.calibration import calibration_report, fit_platt, recalibrate
from app.replay.models import Outcome, Prediction, Status

UTC = timezone.utc
T0 = datetime(2023, 1, 2, tzinfo=UTC)


def frame_from_returns(r, start=T0):
    c = 1.1 * np.exp(np.cumsum(r))
    o = np.r_[c[0], c[:-1]]
    idx = pd.date_range(start, periods=len(c), freq="1h", tz="UTC")
    return pd.DataFrame({"open_time": idx, "open": o, "high": np.maximum(o, c) * 1.00002,
                         "low": np.minimum(o, c) * 0.99998, "close": c, "volume": 1.0})


def store_with(series: dict) -> InMemoryCandleStore:
    st = InMemoryCandleStore()
    for pair, r in series.items():
        st.upsert(pair, Timeframe.H1, frame_from_returns(r))
    return st


def related_series(n=1500, seed=0):
    rng = np.random.default_rng(seed)
    a = rng.normal(0, 3e-4, n)
    return {
        "EURUSD": a,
        "GBPUSD": 0.9 * a + rng.normal(0, 1.5e-4, n),          # strongly positive
        "USDCHF": -0.9 * a + rng.normal(0, 1.5e-4, n),         # strongly negative
        "AUDJPY": rng.normal(0, 3e-4, n),                      # unrelated
    }


AS_OF = T0 + timedelta(hours=1500)


# ---- correlation -------------------------------------------------------------------

def test_correlation_signs():
    r = correlation_report(TimeGate(store_with(related_series())), AS_OF,
                           ["EURUSD", "GBPUSD", "USDCHF", "AUDJPY"])
    m = r["matrix"]
    assert m["EURUSD"]["GBPUSD"] > 0.8
    assert m["EURUSD"]["USDCHF"] < -0.8
    assert abs(m["EURUSD"]["AUDJPY"]) < 0.15
    assert m["EURUSD"]["EURUSD"] == 1.0


def test_breakdown_detected_when_relationship_flips():
    s = related_series()
    s["GBPUSD"][-50:] = -s["GBPUSD"][-50:]                       # relationship flips recently
    r = correlation_report(TimeGate(store_with(s)), AS_OF, ["EURUSD", "GBPUSD"], recent=50)
    row = r["pairs_detail"][0]
    assert row["breakdown"] and row["corr"] > 0.5 and row["corr_recent"] < -0.5
    assert any("moved" in n for n in r["notes"])


def test_lead_lag_detected():
    rng = np.random.default_rng(3)
    a = rng.normal(0, 3e-4, 1500)
    b = np.r_[np.zeros(2), a[:-2]] * 0.9 + rng.normal(0, 1e-4, 1500)   # b follows a by 2 bars
    r = correlation_report(TimeGate(store_with({"EURUSD": a, "GBPUSD": b})), AS_OF,
                           ["EURUSD", "GBPUSD"])
    ll = r["pairs_detail"][0]["lead_lag"]
    assert ll == {"leader": "EURUSD", "follower": "GBPUSD", "bars": 2,
                  "corr_at_lag": pytest.approx(ll["corr_at_lag"])} and ll["corr_at_lag"] > 0.8


def test_correlation_ignores_future():
    s = related_series()
    full = TimeGate(store_with(s))
    as_of = T0 + timedelta(hours=900, minutes=30)
    trunc = TimeGate(store_with({k: v[:900] for k, v in s.items()}))
    pairs = ["EURUSD", "GBPUSD", "USDCHF"]
    assert correlation_report(full, as_of, pairs, window=400) == \
        correlation_report(trunc, as_of, pairs, window=400)


def test_needs_two_pairs():
    with pytest.raises(ValueError):
        correlation_report(TimeGate(store_with(related_series())), AS_OF, ["EURUSD"])


# ---- exposure ----------------------------------------------------------------------

def test_currency_exposure_spots_hidden_double_bet():
    pos = [{"pair": "EURUSD", "direction": "up"}, {"pair": "USDCHF", "direction": "down"}]
    corr = correlation_report(TimeGate(store_with(related_series())), AS_OF, ["EURUSD", "USDCHF"])
    r = currency_exposure(pos, corr)
    assert r["by_currency"] == {"CHF": 1.0, "EUR": 1.0, "USD": -2.0}
    assert any("USD: net short 2" in w for w in r["warnings"])
    assert any("same bet" in w for w in r["warnings"])


def test_hedged_positions_no_same_bet_warning():
    pos = [{"pair": "EURUSD", "direction": "up"}, {"pair": "USDCHF", "direction": "up"}]
    corr = correlation_report(TimeGate(store_with(related_series())), AS_OF, ["EURUSD", "USDCHF"])
    r = currency_exposure(pos, corr)
    assert r["by_currency"]["USD"] == 0 and not any("same bet" in w for w in r["warnings"])


# ---- calibration -------------------------------------------------------------------

def preds(p_ups, outcomes, start=T0):
    out = []
    for i, (p, y) in enumerate(zip(p_ups, outcomes)):
        pr = Prediction(session_id="s", pair="EURUSD", timeframe=Timeframe.H1, made_at=start,
                        entry_time=start, entry_price=1.1, horizon_bars=1, p_up=float(p),
                        tags=["a"] if i % 2 else ["b"])
        pr.status, pr.went_up, pr.outcome, pr.return_pips = Status.RESOLVED, bool(y), Outcome.HORIZON, 1.0
        pr.resolve_at = start + timedelta(hours=i)
        out.append(pr)
    return out


def honest(n=2000, seed=0):
    rng = np.random.default_rng(seed)
    p = rng.uniform(0.2, 0.8, n)
    return p, rng.random(n) < p


def overconfident(n=2000, seed=1):
    rng = np.random.default_rng(seed)
    p = rng.uniform(0.1, 0.9, n)
    true_p = 0.5 + (p - 0.5) * 0.4          # reality is much closer to 50/50
    return p, rng.random(n) < true_p


def test_honest_forecaster_is_well_calibrated():
    p, y = honest()
    r = calibration_report(preds(p, y))
    assert r["ece"] < 0.04 and abs(r["overconfidence"]) < 0.04
    assert 0.85 < r["recalibration"]["a"] < 1.15
    assert "roughly matches" in r["verdict"]


def test_overconfidence_detected_and_corrected():
    p, y = overconfident()
    r = calibration_report(preds(p, y))
    assert r["overconfidence"] > 0.1 and "overconfident" in r["verdict"]
    assert r["recalibration"]["a"] < 0.6
    assert 0.5 < r["recalibration"]["examples"]["0.8"] < 0.7     # 80% becomes ~62%


def test_recalibration_improves_out_of_sample():
    p, y = overconfident(4000, seed=5)
    m = fit_platt(p[:2000], y[:2000].astype(float))
    raw = ((p[2000:] - y[2000:]) ** 2).mean()
    cal = ((np.array([m(x) for x in p[2000:]]) - y[2000:]) ** 2).mean()
    assert cal < raw


def test_brier_decomposition_adds_up():
    p, y = honest(3000, seed=2)
    p = np.round(p, 1)                      # forecasts on bin centres -> identity is exact-ish
    r = calibration_report(preds(p, y))
    d = r["decomposition"]
    assert r["brier"] == pytest.approx(d["reliability"] - d["resolution"] + d["uncertainty"], abs=0.01)


def test_as_of_and_filters():
    p, y = honest(200)
    ps = preds(p, y)
    cutoff = T0 + timedelta(hours=99)
    assert calibration_report(ps, as_of=cutoff)["count"] == 100
    assert calibration_report(ps, tag="a")["count"] == 100
    assert calibration_report(ps, pair="GBPUSD")["count"] == 0


def test_small_sample_means_no_adjustment():
    p, y = overconfident(20)
    r = recalibrate(preds(p, y), 0.8)
    assert r["calibrated_p_up"] == 0.8 and r["map"]["fitted"] is False


def test_rolling_brier_series():
    p, y = honest(500)
    r = calibration_report(preds(p, y), rolling=50)
    assert 0 < len(r["rolling_brier"]) <= 45


# ---- API ---------------------------------------------------------------------------

def test_api():
    from app.api import replay as replay_api
    from app.data import time_gate
    from app.main import app
    from app.replay.engine import ReplayEngine
    from app.replay.repository import InMemoryJournalRepo

    store = store_with(related_series())
    time_gate.configure(store)
    repo = InMemoryJournalRepo()
    p, y = overconfident(300)
    for pr in preds(p, y):
        repo.save_prediction(pr)
    replay_api.set_engine(ReplayEngine(TimeGate(store), repo))
    c = TestClient(app)
    q = f"as_of={AS_OF.isoformat().replace('+00:00', 'Z')}"
    r = c.get(f"/analysis/correlation?pairs=EURUSD&pairs=GBPUSD&{q}").json()
    assert r["matrix"]["EURUSD"]["GBPUSD"] > 0.8
    e = c.post("/analysis/exposure", json={"as_of": AS_OF.isoformat(), "positions": [
        {"pair": "EURUSD", "direction": "up"}, {"pair": "GBPUSD", "direction": "up"}]}).json()
    assert any("same bet" in w for w in e["warnings"])
    assert c.get("/calibration").json()["count"] == 300
    adj = c.get("/calibration/adjust?p_up=0.85").json()
    assert adj["calibrated_p_up"] < 0.85
    assert c.get("/analysis/correlation?pairs=EURUSD").status_code == 422
