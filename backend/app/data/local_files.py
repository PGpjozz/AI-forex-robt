"""Local file storage for real price data — no Docker or database needed.

Imported 1-minute data is stored as two pre-built timeframes per pair:
  data/candles/EURUSD_M5.pkl  — fine enough for target/stop grading and short charts
  data/candles/EURUSD_H1.pkl  — fast base for H1, H4 and D1
Everything else (M15, M30, H4, D1) is built from these on request by the time gate.
At startup they are loaded into memory (a few MB per pair per year).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .store import COLUMNS, InMemoryCandleStore
from .timeframes import Timeframe

STORED = (Timeframe.M5, Timeframe.H1)


def candles_dir(data_dir: str | Path) -> Path:
    d = Path(data_dir) / "candles"
    d.mkdir(parents=True, exist_ok=True)
    return d


def resample(m1: pd.DataFrame, tf: Timeframe) -> pd.DataFrame:
    """Aggregate M1 rows into `tf` bars (same rules as the time gate)."""
    df = m1[COLUMNS].copy()
    df["bucket"] = df["open_time"].dt.floor(tf.pandas_freq)
    out = df.groupby("bucket", sort=True).agg(
        open=("open", "first"), high=("high", "max"), low=("low", "min"),
        close=("close", "last"), volume=("volume", "sum"))
    return out.reset_index().rename(columns={"bucket": "open_time"})[COLUMNS]


def import_m1(data_dir: str | Path, pair: str, m1: pd.DataFrame) -> dict[str, int]:
    """Merge a chunk of M1 data (e.g. one year) into the stored M5/H1 files.

    Chunks may arrive in any order and may overlap; later data for the same bar wins.
    Bars that straddle two chunks are rebuilt from both, because each stored file is
    recomputed from its own previous bars plus the new chunk's bars.
    """
    pair = pair.upper()
    counts = {}
    for tf in STORED:
        path = candles_dir(data_dir) / f"{pair}_{tf.value}.pkl"
        new = resample(m1, tf)
        if path.exists():
            old = pd.read_pickle(path)
            edge = set(new["open_time"]) & set(old["open_time"])
            if edge:  # a bar split across chunks: merge its parts instead of overwriting
                both = pd.concat([old[old["open_time"].isin(edge)], new[new["open_time"].isin(edge)]])
                merged = both.sort_values("open_time").groupby("open_time", sort=True).agg(
                    open=("open", "first"), high=("high", "max"), low=("low", "min"),
                    close=("close", "last"), volume=("volume", "sum")).reset_index()
                old = old[~old["open_time"].isin(edge)]
                new = pd.concat([new[~new["open_time"].isin(edge)], merged])
            new = pd.concat([old, new])
        new = new.drop_duplicates("open_time", keep="last").sort_values("open_time").reset_index(drop=True)
        new.to_pickle(path)
        counts[tf.value] = len(new)
    return counts


def load_store(data_dir: str | Path) -> InMemoryCandleStore:
    store = InMemoryCandleStore()
    for path in sorted(candles_dir(data_dir).glob("*_*.pkl")):
        pair, tf = path.stem.rsplit("_", 1)
        if tf in Timeframe.__members__:
            store.upsert(pair, Timeframe(tf), pd.read_pickle(path))
    return store


def summary(data_dir: str | Path) -> list[dict]:
    out = []
    for path in sorted(candles_dir(data_dir).glob("*_H1.pkl")):
        df = pd.read_pickle(path)
        out.append({"pair": path.stem.rsplit("_", 1)[0], "h1_bars": len(df),
                    "first": df["open_time"].iloc[0], "last": df["open_time"].iloc[-1]})
    return out
