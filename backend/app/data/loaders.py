"""Parse price files into the standard candle frame (UTC open_time + OHLCV)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from .store import COLUMNS


def load_histdata_m1(path: str | Path) -> pd.DataFrame:
    """HistData.com 'Generic ASCII' M1 files: `20240102 170000;o;h;l;c;v`.

    HistData timestamps are EST *without* daylight saving (fixed UTC-5).
    """
    df = pd.read_csv(path, sep=";", header=None,
                     names=["ts", "open", "high", "low", "close", "volume"])
    local = pd.to_datetime(df["ts"], format="%Y%m%d %H%M%S")
    df["open_time"] = (local + pd.Timedelta(hours=5)).dt.tz_localize("UTC")
    return _clean(df)


def load_generic_csv(path: str | Path, tz: str = "UTC") -> pd.DataFrame:
    """CSV with a header: timestamp/time/date, open, high, low, close[, volume].

    Timestamps are bar OPEN times. Pass `tz` if they are not UTC.
    """
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    ts_col = next((c for c in ("timestamp", "time", "datetime", "date", "open_time")
                   if c in df.columns), None)
    if ts_col is None:
        raise ValueError(f"No timestamp column found in {path}: {list(df.columns)}")
    ts = pd.to_datetime(df[ts_col])
    df["open_time"] = ts.dt.tz_localize(tz).dt.tz_convert("UTC") if ts.dt.tz is None \
        else ts.dt.tz_convert("UTC")
    if "volume" not in df.columns:
        df["volume"] = 0.0
    return _clean(df)


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df[COLUMNS].dropna()
    df = df.drop_duplicates("open_time", keep="last").sort_values("open_time")
    bad = (df["high"] < df[["open", "close"]].max(axis=1)) | \
          (df["low"] > df[["open", "close"]].min(axis=1))
    if bad.any():
        raise ValueError(f"{int(bad.sum())} rows have high/low inconsistent with open/close")
    return df.reset_index(drop=True)


def synthetic_m1(start: str, days: int, seed: int = 7, price: float = 1.10) -> pd.DataFrame:
    """Random-walk M1 data with weekend gaps — for trying the pipeline offline only."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=days * 1440, freq="1min", tz="UTC")
    idx = idx[~((idx.dayofweek == 5) | ((idx.dayofweek == 6) & (idx.hour < 22))
                | ((idx.dayofweek == 4) & (idx.hour >= 22)))]
    closes = price + np.cumsum(rng.normal(0, 0.00008, len(idx)))
    opens = np.concatenate([[price], closes[:-1]])
    spread = np.abs(rng.normal(0, 0.00005, len(idx)))
    return pd.DataFrame({
        "open_time": idx,
        "open": opens,
        "high": np.maximum(opens, closes) + spread,
        "low": np.minimum(opens, closes) - spread,
        "close": closes,
        "volume": rng.integers(1, 200, len(idx)).astype(float),
    })


def synthetic_market(days: int = 120, seed: int = 11, start: str = "2024-01-01") -> dict[str, pd.DataFrame]:
    """Correlated random-walk M1 data for EURUSD, GBPUSD, USDCHF, USDJPY (demo mode only).

    A shared USD factor drives all four, so correlations look roughly realistic:
    EURUSD/GBPUSD positive, EURUSD/USDCHF negative. There is NO real edge in it.
    """
    rng = np.random.default_rng(seed)
    idx = pd.date_range(start, periods=days * 1440, freq="1min", tz="UTC")
    idx = idx[~((idx.dayofweek == 5) | ((idx.dayofweek == 6) & (idx.hour < 22))
                | ((idx.dayofweek == 4) & (idx.hour >= 22)))]
    n = len(idx)
    usd = rng.normal(0, 6e-5, n)
    spec = {"EURUSD": (1.10, -1.0, 4e-5), "GBPUSD": (1.27, -0.9, 5e-5),
            "USDCHF": (0.88, 0.95, 4e-5), "USDJPY": (148.0, 0.7, 6e-5)}
    out = {}
    for pair, (price, beta, own) in spec.items():
        r = beta * usd + rng.normal(0, own, n)
        closes = price * np.exp(np.cumsum(r))
        opens = np.concatenate([[price], closes[:-1]])
        wick = np.abs(rng.normal(0, own * 0.6, n)) * closes
        out[pair] = pd.DataFrame({"open_time": idx, "open": opens,
                                  "high": np.maximum(opens, closes) + wick,
                                  "low": np.minimum(opens, closes) - wick,
                                  "close": closes, "volume": rng.integers(1, 200, n).astype(float)})
    return out
