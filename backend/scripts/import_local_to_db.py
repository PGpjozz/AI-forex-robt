"""Copy local-mode data into PostgreSQL/TimescaleDB.

  python -m scripts.import_local_to_db            # only if the local files changed
  python -m scripts.import_local_to_db --force    # always

Copies the candle files in data/candles (from load-real-data.bat) and the replay
sessions + predictions in data/journal.sqlite. Safe to re-run: rows are upserted.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

from app import config
from app.data.local_files import candles_dir
from app.data.store import PostgresCandleStore
from app.data.timeframes import Timeframe
from app.replay.repository import PostgresJournalRepo, SqliteJournalRepo


def wait_for_db(dsn: str, seconds: int = 120) -> None:
    import psycopg

    deadline = time.time() + seconds
    while True:
        try:
            with psycopg.connect(dsn, connect_timeout=3) as c:
                c.execute("SELECT 1 FROM candles LIMIT 1")
                c.execute("SELECT 1 FROM predictions LIMIT 1")
            return
        except Exception as e:  # not up yet, or schema still being created
            if time.time() > deadline:
                raise SystemExit(f"Database not ready after {seconds}s: {e}") from None
            time.sleep(2)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--force", action="store_true")
    p.add_argument("--data-dir", default=config.DATA_DIR)
    a = p.parse_args()

    data = Path(a.data_dir)
    marker = data / ".imported_to_db"
    files = sorted(candles_dir(data).glob("*_*.pkl"))
    journal = data / "journal.sqlite"
    sources = files + ([journal] if journal.exists() else [])
    if not sources:
        print("No local data to import. Run load-real-data.bat first.")
        return 1
    newest = max(f.stat().st_mtime for f in sources)
    if not a.force and marker.exists() and marker.stat().st_mtime >= newest:
        print("Database already has the latest local data.")
        return 0

    print("Waiting for the database...", flush=True)
    wait_for_db(config.DATABASE_URL)
    store = PostgresCandleStore(config.DATABASE_URL)
    for f in files:
        pair, tf = f.stem.rsplit("_", 1)
        df = pd.read_pickle(f)
        t = time.time()
        store.upsert(pair, Timeframe(tf), df)
        print(f"  {pair} {tf}: {len(df):,} candles ({time.time() - t:.0f}s)", flush=True)

    if journal.exists():
        # Only ADD what the database lacks: never overwrite newer database rows
        # (e.g. a prediction graded in Docker mode) with an older local copy.
        src, dst = SqliteJournalRepo(str(journal)), PostgresJournalRepo(config.DATABASE_URL)
        have_s = {x.id for x in dst.list_sessions()}
        have_p = {x.id for x in dst.list_predictions()}
        new_s = [x for x in reversed(src.list_sessions()) if x.id not in have_s]
        new_p = [x for x in src.list_predictions() if x.id not in have_p]
        for x in new_s:
            dst.save_session(x)
        for x in new_p:
            dst.save_prediction(x)
        print(f"  journal: added {len(new_s)} sessions, {len(new_p)} predictions", flush=True)

    marker.touch()
    print("Import complete.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
