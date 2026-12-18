"""Causal indicators: every value at bar i uses only bars 0..i."""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def wilder(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(alpha=1 / n, adjust=False).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    prev = df["close"].shift(1)
    return pd.concat([df["high"] - df["low"], (df["high"] - prev).abs(),
                      (df["low"] - prev).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return wilder(true_range(df), n)


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = wilder(d.clip(lower=0), n)
    down = wilder((-d).clip(lower=0), n)
    rs = up / down.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.where(down != 0, 100.0).where(d.notna().cumsum() > 0)


def adx(df: pd.DataFrame, n: int = 14) -> pd.Series:
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = np.where((up > down) & (up > 0), up, 0.0)
    minus_dm = np.where((down > up) & (down > 0), down, 0.0)
    tr = wilder(true_range(df), n)
    plus_di = 100 * wilder(pd.Series(plus_dm, index=df.index), n) / tr
    minus_di = 100 * wilder(pd.Series(minus_dm, index=df.index), n) / tr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return wilder(dx.fillna(0), n)


def rolling_pct_rank(s: pd.Series, n: int) -> pd.Series:
    """Share of the previous (up to n-1) values below the current one (0..1). Causal.

    Same result as s.rolling(n, min_periods).apply(lambda w: (w[:-1] < w[-1]).mean()),
    but vectorised: one pass per lag instead of one Python call per bar.
    """
    x = s.to_numpy(dtype=float)
    m = len(x)
    min_periods = max(20, n // 5)
    below = np.zeros(m)
    for k in range(1, n):
        if k >= m:
            break
        below[k:] += x[:-k] < x[k:]
    prev_count = np.minimum(np.arange(m), n - 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = below / prev_count
    out[np.arange(m) + 1 < min_periods] = np.nan
    return pd.Series(out, index=s.index)
