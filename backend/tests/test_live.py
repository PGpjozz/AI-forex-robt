"""Live OANDA sync, tested against recorded-style responses (no network)."""
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.data.store import InMemoryCandleStore
from app.data.time_gate import TimeGate
from app.data.timeframes import Timeframe
from app.live import oanda
from app.replay.engine import ReplayEngine
from app.replay.repository import InMemoryJournalRepo

UTC = timezone.utc


def candle(t, o, h, low, c, complete=True):
    return {"time": t.strftime("%Y-%m-%dT%H:%M:%S.000000000Z"), "complete": complete, "volume": 10,
            "bid": {"o": f"{o:.5f}", "h": f"{h:.5f}", "l": f"{low:.5f}", "c": f"{c:.5f}"}}


class FakeOanda:
    """Serves candles up to `now`, the last one incomplete, like the real API."""

    def __init__(self, now):
        self.now, self.calls = now, []

    def get(self, url, headers, params, timeout):
        self.calls.append((url, dict(params)))
        assert headers["Authorization"] == "Bearer test-token"
        step = {"M15": timedelta(minutes=15), "H1": timedelta(hours=1)}[params["granularity"]]
        if "from" in params:
            t = pd.Timestamp(params["from"]).to_pydatetime()
        else:
            t = self.now - step * 400
        t = t.replace(minute=(t.minute // (step.seconds // 60 % 60 or 60)) * (step.seconds // 60 % 60 or 60)
                      if step < timedelta(hours=1) else 0, second=0, microsecond=0)
        out = []
        price = 1.1
        while t + step <= self.now + step and len(out) < params["count"]:
            out.append(candle(t, price, price + 0.001, price - 0.001, price + 0.0002,
                              complete=t + step <= self.now))
            price += 0.0002
            t += step
        return Resp({"instrument": "EUR_USD", "candles": out})


class Resp:
    def __init__(self, payload, code=200):
        self.payload, self.status_code = payload, code

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("OANDA_API_TOKEN", "test-token")
    oanda._last_sync.clear()


def test_parse_skips_incomplete_and_uses_bid():
    t = datetime(2026, 12, 18, 10, tzinfo=UTC)
    df = oanda.parse_candles({"candles": [candle(t, 1.1, 1.2, 1.0, 1.15), candle(t + timedelta(hours=1), 1, 2, 0.5, 1.5, False)]})
    assert len(df) == 1 and df.close.iloc[0] == 1.15 and df.open_time.iloc[0] == pd.Timestamp(t)


def test_sync_is_incremental_and_complete_only():
    now = datetime(2026, 12, 18, 10, 37, tzinfo=UTC)
    store, fake = InMemoryCandleStore(), FakeOanda(now)
    oanda.sync(store, ["EURUSD"], http=fake)
    h1 = store.last_open_time("EURUSD", Timeframe.H1)
    assert h1 == pd.Timestamp("2026-12-18 09:00", tz="UTC")          # 10:00 bar still forming
    assert store.last_open_time("EURUSD", Timeframe.M15) == pd.Timestamp("2026-12-18 10:15", tz="UTC")
    fake.now = now + timedelta(hours=2)
    r = oanda.sync(store, ["EURUSD"], http=fake, min_interval=0)
    assert r["EURUSD"]["H1"]["new"] == 2
    assert "from" in fake.calls[-1][1]                               # only asked for new candles
    assert oanda.sync(store, ["EURUSD"], http=fake)["EURUSD"] == {"skipped": "synced moments ago"}


def test_sync_without_token(monkeypatch):
    monkeypatch.delenv("OANDA_API_TOKEN")
    with pytest.raises(LookupError, match="OANDA_API_TOKEN"):
        oanda.sync(InMemoryCandleStore(), ["EURUSD"])


def test_live_session_api(monkeypatch):
    from app.api import replay as replay_api
    from app.main import app

    now = datetime(2026, 12, 16, 10, 37, tzinfo=UTC)               # a Wednesday
    fake = FakeOanda(now)
    real_fetch = oanda.fetch
    monkeypatch.setattr(oanda, "fetch", lambda pair, tf, start, http=None: real_fetch(pair, tf, start, http=fake))
    monkeypatch.setattr(oanda, "market_now", lambda: fake.now)
    store = InMemoryCandleStore()
    eng = ReplayEngine(TimeGate(store), InMemoryJournalRepo())
    replay_api.set_engine(eng)
    c = TestClient(app)
    assert c.get("/live/status").json()["configured"] is True
    s = c.post("/live/sessions", json={"pair": "eurusd"}).json()["session"]
    assert s["name"] == "LIVE · EURUSD" and s["clock"].startswith("2026-12-16T10:37")
    p = c.post(f"/replay/sessions/{s['id']}/predictions", json={"timeframe": "H1", "horizon_bars": 2, "p_up": 0.6})
    assert p.status_code == 200, p.text
    fake.now = now + timedelta(hours=3)
    oanda._last_sync.clear()
    r = c.post(f"/live/sessions/{s['id']}/refresh").json()
    assert r["session"]["clock"].startswith("2026-12-16T13:37")
    assert len(r["resolved"]) == 1 and r["resolved"][0]["status"] == "resolved"
    # reopening reuses the same live session
    assert c.post("/live/sessions", json={"pair": "EURUSD"}).json()["session"]["id"] == s["id"]
