"""Replay engine + journal: no backdating, no peeking, correct grading."""
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.data.loaders import synthetic_m1
from app.data.store import InMemoryCandleStore
from app.data.time_gate import TimeGate
from app.data.timeframes import Timeframe
from app.replay.engine import ReplayEngine
from app.replay.models import Outcome, Prediction, Status
from app.replay.repository import InMemoryJournalRepo
from app.replay.scoring import score

UTC = timezone.utc
T0 = datetime(2024, 1, 8, tzinfo=UTC)  # a Monday
PAIR = "EURUSD"


def flat_m1(days=2, price=1.1000):
    idx = pd.date_range(T0, periods=days * 1440, freq="1min", tz="UTC")
    return pd.DataFrame({"open_time": idx, "open": price, "high": price + 0.0001,
                         "low": price - 0.0001, "close": price, "volume": 1.0})


def set_bar(df, when, high=None, low=None, close=None):
    i = df.index[df.open_time == pd.Timestamp(when)][0]
    if close is not None:
        df.loc[i, ["close"]] = close
        df.loc[i, "high"] = max(df.loc[i, "high"], close)
        df.loc[i, "low"] = min(df.loc[i, "low"], close)
    if high is not None:
        df.loc[i, "high"] = high
    if low is not None:
        df.loc[i, "low"] = low


def engine_for(df):
    store = InMemoryCandleStore()
    store.upsert(PAIR, Timeframe.M1, df)
    return ReplayEngine(TimeGate(store), InMemoryJournalRepo())


def session(eng, start_h=10, hours=24):
    return eng.create_session(PAIR, T0 + timedelta(hours=start_h),
                              T0 + timedelta(hours=start_h + hours), "H1")


# ---- clock rules ------------------------------------------------------------------

def test_clock_only_moves_forward_and_stops_at_end():
    eng = engine_for(flat_m1()); s = session(eng, hours=3)
    with pytest.raises(ValueError):
        eng.step(s.id, 0)
    with pytest.raises(ValueError):
        eng.jump_to(s.id, s.clock - timedelta(minutes=1))
    s2, _ = eng.step(s.id, 50)
    assert s2.clock == s.end


def test_view_matches_time_gate_at_clock():
    eng = engine_for(flat_m1()); s = session(eng)
    eng.jump_to(s.id, T0 + timedelta(hours=12, minutes=30))
    df = eng.view(s.id, "H1", 5)
    assert df.close_time.max() == pd.Timestamp(T0 + timedelta(hours=12))


# ---- making predictions ------------------------------------------------------------

def test_prediction_is_stamped_with_clock_and_last_closed_bar():
    df = flat_m1(); set_bar(df, T0 + timedelta(hours=9, minutes=59), close=1.1010)
    eng = engine_for(df); s = session(eng)
    eng.jump_to(s.id, T0 + timedelta(hours=10, minutes=20))
    p = eng.predict(s.id, "H1", 3, 0.6)
    assert p.made_at == T0 + timedelta(hours=10, minutes=20)
    assert p.entry_time == T0 + timedelta(hours=10)       # 09:00 bar closed at 10:00
    assert p.entry_price == pytest.approx(1.1010)
    assert p.resolve_at is None and p.horizon_bars == 3


@pytest.mark.parametrize("p_up,target,stop", [
    (0.7, 1.0990, None),   # up call, target below entry
    (0.7, None, 1.1010),   # up call, stop above entry
    (0.3, 1.1010, None),   # down call, target above entry
])
def test_rejects_inconsistent_levels(p_up, target, stop):
    eng = engine_for(flat_m1()); s = session(eng)
    eng.step(s.id)
    with pytest.raises(ValueError):
        eng.predict(s.id, "H1", 2, p_up, target, stop)


def test_rejects_horizon_past_session_end_and_certainty():
    eng = engine_for(flat_m1()); s = session(eng, hours=3)
    with pytest.raises(ValueError):
        eng.predict(s.id, "H1", 10, 0.6)
    with pytest.raises(ValueError):
        eng.predict(s.id, "H1", 1, 1.0)


# ---- grading -----------------------------------------------------------------------

def test_not_graded_until_clock_reaches_horizon():
    eng = engine_for(flat_m1()); s = session(eng)
    p = eng.predict(s.id, "H1", 2, 0.6)
    _, resolved = eng.step(s.id, 1)
    assert resolved == [] and eng.repo.list_predictions(s.id)[0].status is Status.OPEN
    _, resolved = eng.step(s.id, 1)
    assert [r.id for r in resolved] == [p.id]


def test_target_hit_first():
    df = flat_m1()
    set_bar(df, T0 + timedelta(hours=10, minutes=15), high=1.1030)
    set_bar(df, T0 + timedelta(hours=10, minutes=40), low=1.0970)
    eng = engine_for(df); s = session(eng)
    eng.predict(s.id, "H1", 2, 0.7, target=1.1025, stop=1.0975)
    _, (r,) = eng.step(s.id, 2)
    assert r.outcome is Outcome.TARGET and r.exit_price == 1.1025
    assert r.return_pips == pytest.approx(25.0) and r.went_up is True


def test_stop_hit_first_on_down_call():
    df = flat_m1()
    set_bar(df, T0 + timedelta(hours=10, minutes=5), high=1.1030)
    eng = engine_for(df); s = session(eng)
    eng.predict(s.id, "H1", 2, 0.2, target=1.0950, stop=1.1020)
    _, (r,) = eng.step(s.id, 2)
    assert r.outcome is Outcome.STOP and r.return_pips == pytest.approx(-20.0)


def test_both_levels_in_one_bar_counts_as_stop():
    df = flat_m1()
    set_bar(df, T0 + timedelta(hours=10, minutes=5), high=1.1030, low=1.0970)
    eng = engine_for(df); s = session(eng)
    eng.predict(s.id, "H1", 2, 0.7, target=1.1025, stop=1.0975)
    _, (r,) = eng.step(s.id, 2)
    assert r.outcome is Outcome.STOP


def test_horizon_close_used_when_no_level_hit():
    df = flat_m1()
    set_bar(df, T0 + timedelta(hours=11, minutes=59), close=1.0995)
    eng = engine_for(df); s = session(eng)
    eng.predict(s.id, "H1", 2, 0.65)
    _, (r,) = eng.step(s.id, 2)
    assert r.outcome is Outcome.HORIZON and r.went_up is False
    assert r.return_pips == pytest.approx(-5.0)


def test_horizon_counts_trading_bars_across_weekend():
    df = synthetic_m1("2024-01-01", days=14)
    eng = engine_for(df)
    fri_18 = datetime(2024, 1, 5, 18, tzinfo=UTC)
    s = eng.create_session(PAIR, fri_18, datetime(2024, 1, 9, tzinfo=UTC), "H1")
    eng.predict(s.id, "H1", 6, 0.6)  # 4 bars left on Friday + 2 on Sunday night
    s2, resolved = eng.jump_to(s.id, datetime(2024, 1, 7, 23, 30, tzinfo=UTC))
    assert resolved == []                      # only 5 bars closed so far
    _, (r,) = eng.jump_to(s.id, datetime(2024, 1, 8, 0, 0, tzinfo=UTC))
    assert r.status is Status.RESOLVED
    assert r.resolve_at == datetime(2024, 1, 8, 0, 0, tzinfo=UTC)


def test_void_when_session_ends_before_horizon():
    df = synthetic_m1("2024-01-01", days=14)
    eng = engine_for(df)
    s = eng.create_session(PAIR, datetime(2024, 1, 5, 18, tzinfo=UTC),
                           datetime(2024, 1, 6, 2, tzinfo=UTC), "H1")  # ends in the weekend
    eng.predict(s.id, "H1", 6, 0.6)
    _, (r,) = eng.step(s.id, 100)
    assert r.status is Status.VOID


def test_jpy_pip_size():
    df = flat_m1(price=150.00)
    set_bar(df, T0 + timedelta(hours=11, minutes=59), close=150.25)
    store = InMemoryCandleStore(); store.upsert("USDJPY", Timeframe.M1, df)
    eng = ReplayEngine(TimeGate(store), InMemoryJournalRepo())
    s = eng.create_session("USDJPY", T0 + timedelta(hours=10), T0 + timedelta(hours=20))
    eng.predict(s.id, "H1", 2, 0.6)
    _, (r,) = eng.step(s.id, 2)
    assert r.return_pips == pytest.approx(25.0)


def test_grading_ignores_data_after_horizon():
    """Same predictions graded with and without post-horizon data must match."""
    full = synthetic_m1("2024-01-01", days=14)
    start, horizon_end = datetime(2024, 1, 3, tzinfo=UTC), datetime(2024, 1, 5, tzinfo=UTC)
    results = []
    for df in (full, full[full.open_time < horizon_end]):
        eng = engine_for(df)
        s = eng.create_session(PAIR, start, horizon_end, "H1")
        for i in range(8):
            eng.predict(s.id, "H1", 4, 0.55 + i * 0.05, rationale=str(i))
            eng.step(s.id, 5)
        eng.jump_to(s.id, horizon_end) if eng.repo.get_session(s.id).clock < horizon_end else None
        results.append([(p.outcome, p.exit_price, p.went_up) for p in eng.repo.list_predictions(s.id)])
    assert results[0] == results[1]


# ---- scoring -----------------------------------------------------------------------

def _resolved(p_up, went_up, pips=10.0, tags=()):
    p = Prediction(session_id="s", pair=PAIR, timeframe=Timeframe.H1, made_at=T0, entry_time=T0,
                   entry_price=1.1, resolve_at=T0, horizon_bars=1, p_up=p_up, tags=list(tags))
    p.status, p.went_up, p.return_pips, p.outcome = Status.RESOLVED, went_up, pips, Outcome.HORIZON
    return p


def test_brier_and_calibration():
    ps = [_resolved(0.8, True), _resolved(0.8, False), _resolved(0.3, False, tags=["breakout"])]
    s = score(ps)
    assert s["brier"] == pytest.approx(round((0.04 + 0.64 + 0.09) / 3, 4))
    assert s["hit_rate"] == pytest.approx(round(2 / 3, 3))
    buckets = {b["bucket"]: b for b in s["calibration"]}
    assert buckets["80%-90%"]["count"] == 2 and buckets["70%-80%"]["count"] == 1
    assert s["by_tag"]["breakout"]["hit_rate"] == 1.0
    assert s["small_sample_warning"] is True


def test_score_with_nothing_resolved():
    assert "note" in score([])


# ---- API ---------------------------------------------------------------------------

def test_api_full_loop():
    from app.api import replay as replay_api
    from app.main import app

    replay_api.set_engine(engine_for(flat_m1()))
    c = TestClient(app)  # no `with`: skips the Postgres startup hook
    s = c.post("/replay/sessions", json={"pair": "eurusd", "start": "2024-01-08T10:00:00Z",
                                          "end": "2024-01-09T10:00:00Z"}).json()
    assert len(c.get(f"/replay/sessions/{s['id']}/candles?lookback=5").json()) == 5
    p = c.post(f"/replay/sessions/{s['id']}/predictions",
               json={"horizon_bars": 2, "p_up": 0.6, "tags": ["test"]}).json()
    assert p["status"] == "open" and p["direction"] == "up"
    r = c.post(f"/replay/sessions/{s['id']}/step", json={"bars": 2}).json()
    assert r["resolved"][0]["id"] == p["id"]
    assert c.get(f"/replay/sessions/{s['id']}/score").json()["resolved"] == 1
    assert c.post(f"/replay/sessions/{s['id']}/predictions",
                  json={"horizon_bars": 1000, "p_up": 0.6}).status_code in (400, 422)


def test_no_predictions_while_market_closed():
    df = synthetic_m1("2024-01-01", days=14)
    eng = engine_for(df)
    s = eng.create_session(PAIR, datetime(2024, 1, 6, 12, tzinfo=UTC),   # Saturday
                           datetime(2024, 1, 10, tzinfo=UTC), "H1")
    with pytest.raises(ValueError, match="closed"):
        eng.predict(s.id, "H1", 4, 0.6)
    eng.jump_to(s.id, datetime(2024, 1, 7, 23, 0, tzinfo=UTC))          # Sunday after reopen
    assert eng.predict(s.id, "H1", 4, 0.6).status is Status.OPEN
