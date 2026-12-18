"""Autopilot backtest: finds a real edge, finds none in noise, never peeks."""
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from app.data.store import InMemoryCandleStore
from app.data.time_gate import TimeGate
from app.data.timeframes import Timeframe
from app.replay import autopilot
from app.replay.autopilot import AutopilotParams
from app.replay.engine import ReplayEngine
from app.replay.repository import InMemoryJournalRepo
from scripts.demo_patterns import planted_h1

UTC = timezone.utc


def random_h1(n=4000, seed=4):
    rng = np.random.default_rng(seed)
    c = 1.1 + np.cumsum(rng.normal(0, 2, n)) * 1e-4
    o = np.r_[c[0], c[:-1]]
    idx = pd.date_range("2023-01-02", periods=n, freq="1h", tz="UTC")
    return pd.DataFrame({"open_time": idx, "open": o, "high": np.maximum(o, c) + 2e-5,
                         "low": np.minimum(o, c) - 2e-5, "close": c, "volume": 1.0})


def engine_for(df):
    st = InMemoryCandleStore()
    st.upsert("EURUSD", Timeframe.H1, df)
    return ReplayEngine(TimeGate(st), InMemoryJournalRepo())


PARAMS = dict(window=24, horizon=12, k=25, step_bars=6, min_matches=20)


def run(df, start_h, end_h, **kw):
    eng = engine_for(df)
    t0 = df.open_time.iloc[0].to_pydatetime()
    s = eng.create_session("EURUSD", t0 + timedelta(hours=start_h), t0 + timedelta(hours=end_h))
    job = autopilot.start(eng, s.id, AutopilotParams(**(PARAMS | kw)), background=False)
    return eng, s, job


def test_finds_planted_edge_and_self_calibrates():
    eng, s, job = run(planted_h1(), 2000, 4400)
    st = autopilot.status(eng, job)
    assert job.status == "done" and job.steps_done == job.steps_total
    assert st["score"]["resolved"] >= 150
    assert st["score"]["brier_skill"] > 0.1
    assert job.calibrated_calls > 0
    preds = eng.repo.list_predictions(s.id)
    assert all("autopilot" in p.tags and any(t.startswith("strategy:") for t in p.tags) for p in preds)
    # calibration kicks in only after enough calls had been graded
    first_cal = next(i for i, p in enumerate(preds) if "calibrated" in p.tags)
    assert first_cal >= 30
    assert job.calibrated_calls == sum("calibrated" in p.tags for p in preds)
    assert job.calls == len(preds)


def test_no_skill_on_random_walk():
    eng, _, job = run(random_h1(), 1500, 3900)
    sc = autopilot.status(eng, job)["score"]
    assert sc["resolved"] >= 50
    assert abs(sc["brier_skill"]) < 0.1


def test_never_uses_data_after_session_end():
    df = planted_h1()
    t0 = df.open_time.iloc[0]
    cut = t0 + pd.Timedelta(hours=3000)
    a_eng, a_s, _ = run(df, 2000, 3000)
    b_eng, b_s, _ = run(df[df.open_time < cut], 2000, 3000)
    key = lambda e, s: [(p.made_at, p.p_up, p.entry_price, p.status, p.exit_price, tuple(p.tags))
                        for p in e.repo.list_predictions(s.id)]
    assert key(a_eng, a_s) == key(b_eng, b_s) and len(key(a_eng, a_s)) > 20


def test_require_edge_makes_fewer_calls():
    df = random_h1()
    _, _, loose = run(df, 1500, 2700)
    _, _, strict = run(df, 1500, 2700, require_edge=True)
    assert strict.calls < loose.calls


def test_api_locks_session_and_can_stop():
    from app.api import replay as replay_api
    from app.main import app

    eng = engine_for(random_h1(6000))
    replay_api.set_engine(eng)
    c = TestClient(app)
    s = c.post("/replay/sessions", json={"pair": "EURUSD", "start": "2023-03-15T00:00:00Z",
                                          "end": "2023-09-01T00:00:00Z"}).json()
    j = c.post(f"/replay/sessions/{s['id']}/autopilot",
               json={"window": 24, "horizon": 6, "step_bars": 1}).json()
    assert j["status"] == "running" and j["steps_total"] > 100
    assert c.post(f"/replay/sessions/{s['id']}/step", json={"bars": 1}).status_code == 409
    assert c.post(f"/replay/sessions/{s['id']}/autopilot", json={}).status_code == 400
    assert c.get(f"/replay/sessions/{s['id']}/autopilot").json()["id"] == j["id"]
    c.post(f"/replay/autopilot/{j['id']}/stop")
    for _ in range(100):
        st = c.get(f"/replay/autopilot/{j['id']}").json()
        if st["status"] != "running":
            break
        time.sleep(0.05)
    assert st["status"] == "stopped" and st["steps_done"] < st["steps_total"]
    assert c.post(f"/replay/sessions/{s['id']}/step", json={"bars": 1}).status_code == 200
    assert c.get(f"/replay/sessions/{s['id']}/autopilot").json() is None
