"""Upload your local price data and journal to an online PostgreSQL (e.g. Neon).

  python -m scripts.upload_to_cloud          # asks for the connection string (hidden input)

Uploads 15-minute and 1-hour candles (built from the files load-real-data.bat made;
small enough for Neon's free 0.5 GB), creates the tables if needed, and ADDS any
replay sessions/predictions from your local journal that the database lacks.
Safe to re-run, e.g. after downloading new months.
"""
from __future__ import annotations

import getpass
import os
import sys
import time
from pathlib import Path

import pandas as pd

from app import config
from app.data.local_files import candles_dir, resample
from app.data.store import PostgresCandleStore
from app.data.timeframes import Timeframe
from app.replay.repository import PostgresJournalRepo, SqliteJournalRepo
from scripts.init_db import apply_schema

UPLOAD = (Timeframe.M15, Timeframe.H1)


def frames_for(data_dir: Path):
    """Yield (pair, timeframe, frame) for M15 (from local M5) and H1."""
    for h1_path in sorted(candles_dir(data_dir).glob("*_H1.pkl")):
        pair = h1_path.stem.rsplit("_", 1)[0]
        m5_path = h1_path.with_name(f"{pair}_M5.pkl")
        if m5_path.exists():
            yield pair, Timeframe.M15, resample(pd.read_pickle(m5_path), Timeframe.M15)
        yield pair, Timeframe.H1, pd.read_pickle(h1_path)


def main(argv: list[str] | None = None) -> int:
    data_dir = Path(argv[0]) if argv else Path(config.DATA_DIR)
    dsn = os.getenv("CLOUD_DATABASE_URL", "").strip()
    saved = data_dir / "cloud_database_url.txt"   # optional; data/ is never committed
    if not dsn and saved.exists():
        dsn = saved.read_text().strip()
        print(f"Using the connection string saved in {saved}.")
    if not dsn:
        print("Paste your Neon connection string (it starts with postgresql://).")
        print("Typing is hidden. Right-click or Ctrl+V to paste, then press Enter.")
        dsn = getpass.getpass("> ").strip().strip('"')
    if not dsn.startswith(("postgres://", "postgresql://")):
        print("That doesn't look like a PostgreSQL connection string.")
        return 1

    print("\nPreparing tables...", flush=True)
    apply_schema(dsn)
    store = PostgresCandleStore(dsn)
    any_data = False
    for pair, tf, df in frames_for(data_dir):
        any_data = True
        t = time.time()
        store.upsert(pair, tf, df)
        print(f"  {pair} {tf.value}: {len(df):,} candles uploaded ({time.time() - t:.0f}s)", flush=True)
    if not any_data:
        print("No local price data found. Run load-real-data.bat first.")
        return 1

    journal = data_dir / "journal.sqlite"
    if journal.exists():
        src, dst = SqliteJournalRepo(str(journal)), PostgresJournalRepo(dsn)
        have_s = {x.id for x in dst.list_sessions()}
        have_p = {x.id for x in dst.list_predictions()}
        new_s = [x for x in reversed(src.list_sessions()) if x.id not in have_s]
        new_p = [x for x in src.list_predictions() if x.id not in have_p]
        for x in new_s:
            dst.save_session(x)
        for x in new_p:
            dst.save_prediction(x)
        print(f"  journal: added {len(new_s)} sessions, {len(new_p)} predictions")
    print("\nUpload complete. Open your online app and refresh the page.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    finally:
        from app.db import close_all
        close_all()
