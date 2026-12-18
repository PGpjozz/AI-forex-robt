"""Market regime tags, computed causally for every bar.

trend:   trend_up / trend_down / range   (ADX strength + direction of the 50-EMA)
vol:     low / normal / high            (ATR% vs its own last 500 bars)
session: asia / london / overlap / new_york / off   (UTC hour, ignores DST shifts)
"""
from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from ..data.time_gate import TimeGate
from ..data.timeframes import Timeframe
from .indicators import adx, atr, ema, rolling_pct_rank

WARMUP = 100
ADX_TREND = 25.0
ADX_RANGE = 20.0
VOL_LOOKBACK = 500


def regime_series(bars: pd.DataFrame) -> pd.DataFrame:
    """Add regime columns to time-gated bars. Rows inside the warm-up get None tags."""
    df = bars.copy()
    df["adx"] = adx(df)
    e50 = ema(df["close"], 50)
    a = atr(df)
    df["ema_slope_atr"] = (e50 - e50.shift(10)) / a       # 10-bar EMA change, in ATRs
    df["atr_pct"] = a / df["close"]
    df["vol_rank"] = rolling_pct_rank(df["atr_pct"], VOL_LOOKBACK)

    trend = np.where((df["adx"] >= ADX_TREND) & (df["ema_slope_atr"] > 0.5), "trend_up",
             np.where((df["adx"] >= ADX_TREND) & (df["ema_slope_atr"] < -0.5), "trend_down",
             np.where(df["adx"] < ADX_RANGE, "range", "transition")))
    vol = np.where(df["vol_rank"] < 1 / 3, "low", np.where(df["vol_rank"] > 2 / 3, "high", "normal"))
    df["trend"] = trend
    df["vol"] = np.where(df["vol_rank"].isna(), None, vol)
    warm = np.arange(len(df)) < WARMUP
    for col in ("trend", "vol"):
        vals = df[col].astype(object)
        # pandas 3 turns None into NaN in string columns; keep real None so JSON and tags stay clean
        df[col] = pd.Series(np.where(warm | vals.isna().to_numpy(), None, vals.to_numpy()),
                            index=df.index, dtype=object)
    df["session"] = df["open_time"].dt.hour.map(_session)
    return df


def _session(hour: int) -> str:
    if 12 <= hour < 16:
        return "overlap"
    if 7 <= hour < 12:
        return "london"
    if 16 <= hour < 21:
        return "new_york"
    if hour >= 23 or hour < 7:
        return "asia"
    return "off"


def regime_at(gate: TimeGate, as_of: datetime, pair: str,
              timeframe: Timeframe | str = Timeframe.H1, history: int = 1500) -> dict:
    bars = gate.get_data_as_of(as_of, pair, timeframe, lookback=history)
    if len(bars) <= WARMUP:
        return {"pair": pair, "timeframe": Timeframe(timeframe).value, "as_of": as_of,
                "trend": None, "vol": None, "session": None,
                "note": f"Need more than {WARMUP} closed candles"}
    last = regime_series(bars).iloc[-1]
    intraday = Timeframe(timeframe).delta.total_seconds() <= 3600
    return {
        "pair": pair, "timeframe": Timeframe(timeframe).value, "as_of": as_of,
        "bar_close_time": last["close_time"].to_pydatetime(),
        "trend": last["trend"], "vol": last["vol"],
        "session": last["session"] if intraday else None,  # sessions mean nothing on H4/D1
        "adx": round(float(last["adx"]), 1),
        "ema_slope_atr": round(float(last["ema_slope_atr"]), 2),
        "vol_rank": None if pd.isna(last["vol_rank"]) else round(float(last["vol_rank"]), 2),
    }


def regime_tags(info: dict) -> list[str]:
    tags = []
    for key in ("trend", "vol", "session"):
        if info.get(key):
            tags.append(f"{'regime' if key == 'trend' else key}:{info[key]}")
    return tags
