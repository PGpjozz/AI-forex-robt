"""Load price files into TimescaleDB.

Examples (run from the backend folder):
  python -m scripts.ingest histdata EURUSD data/DAT_ASCII_EURUSD_M1_2024.csv
  python -m scripts.ingest csv GBPUSD data/gbpusd_h1.csv --timeframe H1
  python -m scripts.ingest synthetic EURUSD --days 60
"""
import argparse

from app import config
from app.data import loaders
from app.data.store import PostgresCandleStore
from app.data.timeframes import Timeframe


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("kind", choices=["histdata", "csv", "synthetic"])
    p.add_argument("pair")
    p.add_argument("files", nargs="*")
    p.add_argument("--timeframe", default="M1", choices=[t.value for t in Timeframe])
    p.add_argument("--tz", default="UTC", help="timezone of timestamps in a generic CSV")
    p.add_argument("--days", type=int, default=60)
    a = p.parse_args()

    store = PostgresCandleStore(config.DATABASE_URL)
    pair, tf = a.pair.upper(), Timeframe(a.timeframe)

    if a.kind == "synthetic":
        frames = [loaders.synthetic_m1("2024-01-01", a.days)]
        tf = Timeframe.M1
    elif a.kind == "histdata":
        frames = [loaders.load_histdata_m1(f) for f in a.files]
        tf = Timeframe.M1
    else:
        frames = [loaders.load_generic_csv(f, tz=a.tz) for f in a.files]

    for df in frames:
        print(f"{pair} {tf.value}: {len(df):,} rows "
              f"{df.open_time.min()} -> {df.open_time.max()}")
        store.upsert(pair, tf, df)
    print("done")


if __name__ == "__main__":
    main()
