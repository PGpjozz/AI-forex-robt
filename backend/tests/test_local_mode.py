"""Local (no-Docker) mode: HistData parsing, file store, SQLite journal."""
import io
import zipfile
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from app.data.loaders import load_histdata_m1
from app.data.local_files import import_m1, load_store, resample, summary
from app.data.time_gate import TimeGate
from app.data.timeframes import Timeframe
from app.replay.engine import ReplayEngine
from app.replay.models import Status
from app.replay.repository import SqliteJournalRepo
from scripts.download_histdata import find_token, periods, read_zip

UTC = timezone.utc


def histdata_csv(start_est: str, minutes: int, seed=0) -> str:
    """Text in HistData's Generic ASCII M1 format (EST, no DST)."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start_est, periods=minutes, freq="1min")
    c = 1.1 + np.cumsum(rng.normal(0, 1e-4, minutes))
    o = np.r_[c[0], c[:-1]]
    h, low = np.maximum(o, c) + 2e-5, np.minimum(o, c) - 2e-5
    return "\n".join(f"{t:%Y%m%d %H%M%S};{a:.5f};{b:.5f};{d:.5f};{e:.5f};0"
                     for t, a, b, d, e in zip(idx, o, h, low, c))


def zipped(text: str, name="DAT_ASCII_EURUSD_M1_2024.csv") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, text)
    return buf.getvalue()


def test_find_token_both_attribute_orders():
    assert find_token('<input type="hidden" id="tk" value="abc123">') == "abc123"
    assert find_token("<input value='xyz' name='tk' id='tk' />") == "xyz"
    assert find_token("<html>nothing</html>") is None


def test_read_zip_converts_est_to_utc():
    m1 = read_zip(zipped(histdata_csv("2024-01-02 00:00", 10)))
    assert len(m1) == 10
    assert m1.open_time.iloc[0] == pd.Timestamp("2024-01-02 05:00", tz="UTC")
    with pytest.raises(LookupError):
        read_zip(zipped("x", name="readme.txt"))


def test_periods_years_then_current_months():
    got = list(periods(2023, datetime(2025, 3, 10, tzinfo=UTC)))
    assert got == [(2023, None), (2024, None), (2025, 1), (2025, 2), (2025, 3)]


def test_import_merges_chunks_and_matches_resample(tmp_path):
    text = histdata_csv("2024-01-02 00:00", 3 * 1440)
    m1 = load_histdata_m1(io.StringIO(text))
    half = len(m1) // 2 + 17                      # split mid-hour on purpose
    import_m1(tmp_path, "eurusd", m1.iloc[:half])
    counts = import_m1(tmp_path, "EURUSD", m1.iloc[half:])
    h1 = pd.read_pickle(tmp_path / "candles" / "EURUSD_H1.pkl")
    expected = resample(m1, Timeframe.H1)
    pd.testing.assert_frame_equal(h1.reset_index(drop=True), expected.reset_index(drop=True))
    assert counts == {"M5": 3 * 288, "H1": 72}
    (row,) = summary(tmp_path)
    assert row["pair"] == "EURUSD" and row["h1_bars"] == 72


def test_reimport_is_idempotent(tmp_path):
    m1 = load_histdata_m1(io.StringIO(histdata_csv("2024-01-02 00:00", 600)))
    a = import_m1(tmp_path, "EURUSD", m1)
    b = import_m1(tmp_path, "EURUSD", m1)
    assert a == b


def test_loaded_store_serves_time_gate(tmp_path):
    m1 = load_histdata_m1(io.StringIO(histdata_csv("2024-01-02 00:00", 5 * 1440)))
    import_m1(tmp_path, "EURUSD", m1)
    gate = TimeGate(load_store(tmp_path))
    as_of = datetime(2024, 1, 5, 12, 7, tzinfo=UTC)
    h4 = gate.get_data_as_of(as_of, "EURUSD", "H4", lookback=5)
    m15 = gate.get_data_as_of(as_of, "EURUSD", "M15", lookback=4)
    assert h4["close_time"].iloc[-1] == pd.Timestamp("2024-01-05 12:00", tz="UTC")
    assert m15["close_time"].iloc[-1] == pd.Timestamp("2024-01-05 12:00", tz="UTC")
    assert gate.catalog()[0]["timeframes"] == ["M5", "H1"]


def test_sqlite_journal_survives_restart(tmp_path):
    m1 = load_histdata_m1(io.StringIO(histdata_csv("2024-01-02 00:00", 5 * 1440)))
    import_m1(tmp_path, "EURUSD", m1)
    gate = TimeGate(load_store(tmp_path))
    db = str(tmp_path / "journal.sqlite")
    eng = ReplayEngine(gate, SqliteJournalRepo(db))
    s = eng.create_session("EURUSD", datetime(2024, 1, 4, 10, tzinfo=UTC),
                           datetime(2024, 1, 6, 4, tzinfo=UTC), "H1", name="real data")
    p = eng.predict(s.id, "H1", 3, 0.65, target=None, stop=None, rationale="test", tags=["x"])
    eng.step(s.id, 3)

    eng2 = ReplayEngine(gate, SqliteJournalRepo(db))           # "restart"
    s2 = eng2.repo.get_session(s.id)
    assert s2.clock == s.clock + timedelta(hours=3) and s2.name == "real data"
    (p2,) = eng2.repo.list_predictions(s.id)
    assert p2.id == p.id and p2.status is Status.RESOLVED and p2.tags[0] == "x"
    assert p2.resolve_at is not None and p2.return_pips is not None
    assert [x.id for x in eng2.repo.list_sessions()] == [s.id]


def test_local_mode_startup(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import config, main

    m1 = load_histdata_m1(io.StringIO(histdata_csv("2024-01-02 00:00", 3 * 1440)))
    import_m1(tmp_path, "EURUSD", m1)
    monkeypatch.setattr(config, "MODE", "local")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    with TestClient(main.app) as c:
        assert c.get("/health").json()["mode"] == "local"
        assert c.get("/pairs").json()[0]["pair"] == "EURUSD"
    assert (tmp_path / "journal.sqlite").exists()


def test_local_mode_without_data_fails_clearly(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import config, main

    monkeypatch.setattr(config, "MODE", "local")
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    with pytest.raises(RuntimeError, match="load-real-data"):
        with TestClient(main.app):
            pass
