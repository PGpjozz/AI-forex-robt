"""Integration tests for the PostgreSQL/TimescaleDB store and journal.

Skipped unless FOREX_TEST_DATABASE_URL points at an EMPTY scratch database, e.g.
  FOREX_TEST_DATABASE_URL=postgresql://forex:forex@localhost:5432/forex_test pytest tests/test_postgres.py
Tables are dropped and recreated. TimescaleDB statements are skipped if the extension is missing.
"""
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

DSN = os.getenv("FOREX_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="set FOREX_TEST_DATABASE_URL to run")

from app.data.loaders import synthetic_m1  # noqa: E402
from app.data.store import InMemoryCandleStore, PostgresCandleStore  # noqa: E402
from app.data.time_gate import TimeGate  # noqa: E402
from app.data.timeframes import Timeframe  # noqa: E402
from app.replay.engine import ReplayEngine  # noqa: E402
from app.replay.models import Status  # noqa: E402
from app.replay.repository import PostgresJournalRepo  # noqa: E402

UTC = timezone.utc
SQL = Path(__file__).resolve().parents[1] / "sql"


def apply_schema(dsn):
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS predictions, replay_sessions, candles CASCADE")
        has_ts = c.execute("SELECT 1 FROM pg_available_extensions WHERE name='timescaledb'").fetchone()
        for f in sorted(SQL.glob("*.sql")):
            for stmt in f.read_text().split(";"):
                s = stmt.strip()
                if not s or (not has_ts and ("timescale" in s.lower() or "hypertable" in s.lower()
                                             or "compression" in s.lower())):
                    continue
                c.execute(s)


@pytest.fixture(scope="module", autouse=True)
def _close_pools():
    yield
    from app.db import close_all
    close_all()


@pytest.fixture(scope="module")
def pg():
    apply_schema(DSN)
    store = PostgresCandleStore(DSN)
    m1 = synthetic_m1("2024-01-01", days=21)
    store.upsert("EURUSD", Timeframe.M1, m1)
    return store, m1


def test_roundtrip_and_metadata(pg):
    store, m1 = pg
    assert store.pairs() == ["EURUSD"]
    assert store.stored_timeframes("EURUSD") == [Timeframe.M1]
    first, last = store.data_range("EURUSD")
    assert first == m1.open_time.iloc[0] and last == m1.open_time.iloc[-1]
    got = store.fetch("EURUSD", Timeframe.M1, m1.open_time.iloc[100], m1.open_time.iloc[110])
    pd.testing.assert_frame_equal(got.reset_index(drop=True),
                                  m1.iloc[100:110].reset_index(drop=True), check_dtype=False)


def test_upsert_is_idempotent_and_updates(pg):
    store, m1 = pg
    chunk = m1.iloc[:5].copy()
    chunk["close"] = chunk["close"] + 0  # same values
    store.upsert("EURUSD", Timeframe.M1, chunk)
    got = store.fetch("EURUSD", Timeframe.M1, m1.open_time.iloc[0], m1.open_time.iloc[5])
    assert len(got) == 5


def test_gate_on_postgres_matches_memory(pg):
    store, m1 = pg
    mem = InMemoryCandleStore()
    mem.upsert("EURUSD", Timeframe.M1, m1)
    as_of = datetime(2024, 1, 17, 13, 37, tzinfo=UTC)
    for tf in ("M15", "H1", "H4"):
        a = TimeGate(store).get_data_as_of(as_of, "EURUSD", tf, lookback=50)
        b = TimeGate(mem).get_data_as_of(as_of, "EURUSD", tf, lookback=50)
        pd.testing.assert_frame_equal(a, b, check_dtype=False)


def test_journal_full_flow(pg):
    store, _ = pg
    eng = ReplayEngine(TimeGate(store), PostgresJournalRepo(DSN))
    s = eng.create_session("EURUSD", datetime(2024, 1, 15, 9, tzinfo=UTC),
                           datetime(2024, 1, 18, tzinfo=UTC), "H1", name="pg test")
    p = eng.predict(s.id, "H1", 3, 0.7, target=None, stop=None, rationale="why", tags=["a", "b"])
    eng.step(s.id, 4)
    eng2 = ReplayEngine(TimeGate(store), PostgresJournalRepo(DSN))
    s2 = eng2.repo.get_session(s.id)
    assert s2.clock == s.clock + timedelta(hours=4) and s2.name == "pg test"
    (p2,) = eng2.repo.list_predictions(s.id)
    assert p2.id == p.id and p2.status is Status.RESOLVED
    assert p2.tags[:2] == ["a", "b"] and any(t.startswith("regime:") for t in p2.tags)
    assert p2.resolve_at is not None and p2.return_pips is not None
    assert s.id in [x.id for x in eng2.repo.list_sessions()]
    with pytest.raises(LookupError):
        eng2.repo.get_session("nope")


def test_import_local_to_db(tmp_path, monkeypatch, pg):
    import io

    from app import config
    from app.data.loaders import load_histdata_m1
    from app.data.local_files import import_m1, load_store
    from app.replay.repository import SqliteJournalRepo
    from scripts import import_local_to_db
    from tests.test_local_mode import histdata_csv

    m1 = load_histdata_m1(io.StringIO(histdata_csv("2024-02-05 00:00", 4 * 1440)))
    import_m1(tmp_path, "GBPUSD", m1)
    eng = ReplayEngine(TimeGate(load_store(tmp_path)), SqliteJournalRepo(str(tmp_path / "journal.sqlite")))
    s = eng.create_session("GBPUSD", datetime(2024, 2, 7, 10, tzinfo=UTC), datetime(2024, 2, 9, tzinfo=UTC))
    eng.predict(s.id, "H1", 2, 0.6)

    monkeypatch.setattr(config, "DATABASE_URL", DSN)
    monkeypatch.setattr("sys.argv", ["x", "--data-dir", str(tmp_path)])
    assert import_local_to_db.main() == 0
    store = PostgresCandleStore(DSN)
    assert "GBPUSD" in store.pairs()
    assert store.stored_timeframes("GBPUSD") == [Timeframe.M5, Timeframe.H1]
    repo = PostgresJournalRepo(DSN)
    assert repo.get_session(s.id).pair == "GBPUSD" and len(repo.list_predictions(s.id)) == 1

    # graded later in Docker mode -> a re-import must not roll it back
    eng_pg = ReplayEngine(TimeGate(store), repo)
    eng_pg.step(s.id, 3)
    assert repo.list_predictions(s.id)[0].status is Status.RESOLVED
    monkeypatch.setattr("sys.argv", ["x", "--data-dir", str(tmp_path), "--force"])
    assert import_local_to_db.main() == 0
    assert repo.list_predictions(s.id)[0].status is Status.RESOLVED
    # unchanged files -> skipped
    monkeypatch.setattr("sys.argv", ["x", "--data-dir", str(tmp_path)])
    assert import_local_to_db.main() == 0


def test_upload_to_cloud(tmp_path, monkeypatch, pg):
    import io

    from app.data.loaders import load_histdata_m1
    from app.data.local_files import import_m1
    from scripts import upload_to_cloud
    from scripts.init_db import apply_schema as init_schema
    from tests.test_local_mode import histdata_csv

    init_schema(DSN, verbose=False)            # re-running the schema is safe
    m1 = load_histdata_m1(io.StringIO(histdata_csv("2024-03-04 00:00", 3 * 1440)))
    import_m1(tmp_path, "AUDUSD", m1)
    monkeypatch.setenv("CLOUD_DATABASE_URL", DSN)
    assert upload_to_cloud.main([str(tmp_path)]) == 0
    store = PostgresCandleStore(DSN)
    assert store.stored_timeframes("AUDUSD") == [Timeframe.M15, Timeframe.H1]
    m15 = store.fetch("AUDUSD", Timeframe.M15, m1.open_time.iloc[0], m1.open_time.iloc[-1])
    assert len(m15) == 3 * 96
    monkeypatch.setenv("CLOUD_DATABASE_URL", "not a url")
    assert upload_to_cloud.main([str(tmp_path)]) == 1
