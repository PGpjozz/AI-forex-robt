"""Multi-timeframe confluence: do the timeframes agree on direction?

Each timeframe gets three votes in [-1, +1]:
  trend     — close vs 50-EMA and 20-EMA vs 50-EMA
  momentum  — RSI(14) above 55 / below 45, scaled
  position  — where the close sits in the last 20 candles' range
Higher timeframes carry more weight. Optionally the DTW pattern search runs on
each timeframe too, and its suggested p_up is combined across timeframes.
"""
from __future__ import annotations

import math
from datetime import datetime

import numpy as np

from ..data.time_gate import TimeGate
from ..data.timeframes import Timeframe
from ..patterns.search import find_similar
from .indicators import ema, rsi
from .regime import regime_series

DEFAULT_TFS = (Timeframe.M15, Timeframe.H1, Timeframe.H4, Timeframe.D1)
WEIGHTS = {Timeframe.M1: 0.5, Timeframe.M5: 0.75, Timeframe.M15: 1.0, Timeframe.M30: 1.25,
           Timeframe.H1: 1.5, Timeframe.H4: 2.0, Timeframe.D1: 2.5}
MIN_BARS = 60


def timeframe_view(gate: TimeGate, as_of: datetime, pair: str, tf: Timeframe) -> dict:
    bars = gate.get_data_as_of(as_of, pair, tf, lookback=600)
    if len(bars) < MIN_BARS:
        return {"timeframe": tf.value, "available": False, "bars": len(bars)}
    c = bars["close"]
    e20, e50 = ema(c, 20).iloc[-1], ema(c, 50).iloc[-1]
    last = float(c.iloc[-1])
    trend = 0.5 * np.sign(last - e50) + 0.5 * np.sign(e20 - e50)
    r = float(rsi(c).iloc[-1])
    momentum = float(np.clip((r - 50) / 20, -1, 1)) if abs(r - 50) >= 5 else 0.0
    hi, lo = bars["high"].iloc[-20:].max(), bars["low"].iloc[-20:].min()
    position = float(np.clip(2 * (last - lo) / (hi - lo) - 1, -1, 1)) if hi > lo else 0.0
    score = round(float(np.mean([trend, momentum, position])), 3)
    reg = regime_series(bars).iloc[-1] if len(bars) > 100 else None
    return {
        "timeframe": tf.value, "available": True,
        "bar_close_time": bars["close_time"].iloc[-1].to_pydatetime(),
        "score": score, "bias": _bias(score),
        "votes": {"trend": float(trend), "momentum": round(momentum, 3), "position": round(position, 3)},
        "rsi": round(r, 1),
        "regime": None if reg is None else {"trend": reg["trend"], "vol": reg["vol"]},
    }


def confluence(gate: TimeGate, as_of: datetime, pair: str,
               timeframes=DEFAULT_TFS, with_patterns: bool = False,
               pattern_window: int = 32, pattern_horizon: int = 8) -> dict:
    tfs = [Timeframe(t) for t in timeframes]
    views = []
    for tf in tfs:
        try:
            v = timeframe_view(gate, as_of, pair, tf)
        except LookupError:
            v = {"timeframe": tf.value, "available": False, "bars": 0}
        if with_patterns and v.get("available"):
            r = find_similar(gate, as_of, pair, tf, window=pattern_window,
                             horizon=pattern_horizon, k=25, history_bars=10_000)
            v["pattern"] = {"suggested_p_up": r.suggested_p_up, "matches": len(r.matches),
                            "edge_vs_baseline": r.distribution.get("edge_vs_baseline"),
                            "notes": r.notes}
        views.append(v)

    ok = [v for v in views if v.get("available")]
    out = {"pair": pair, "as_of": as_of, "timeframes": views}
    if not ok:
        return out | {"score": None, "bias": "unknown", "note": "Not enough data on any timeframe"}

    w = np.array([WEIGHTS[Timeframe(v["timeframe"])] for v in ok])
    s = np.array([v["score"] for v in ok])
    score = float((w * s).sum() / w.sum())
    signs = np.sign(s[np.abs(s) >= 0.2])
    agreement = float(abs(signs.sum()) / len(ok)) if len(signs) else 0.0
    out |= {"score": round(score, 3), "bias": _bias(score), "agreement": round(agreement, 2),
            "summary": _summary(score, agreement, ok)}

    if with_patterns:
        ps = [(WEIGHTS[Timeframe(v["timeframe"])], v["pattern"]["suggested_p_up"])
              for v in ok if v.get("pattern", {}).get("suggested_p_up") is not None]
        if ps:  # weighted average in log-odds space, then shrunk halfway to 50%
            logit = sum(wt * math.log(p / (1 - p)) for wt, p in ps) / sum(wt for wt, _ in ps)
            out["pattern_p_up"] = round(1 / (1 + math.exp(-0.5 * logit)), 3)
    return out


def _bias(score: float) -> str:
    if score >= 0.5:
        return "strong_bullish"
    if score >= 0.2:
        return "bullish"
    if score <= -0.5:
        return "strong_bearish"
    if score <= -0.2:
        return "bearish"
    return "neutral"


def _summary(score: float, agreement: float, views: list[dict]) -> str:
    bulls = [v["timeframe"] for v in views if v["score"] >= 0.2]
    bears = [v["timeframe"] for v in views if v["score"] <= -0.2]
    if bulls and bears:
        return f"Mixed: bullish on {', '.join(bulls)}; bearish on {', '.join(bears)}."
    if agreement >= 0.75:
        return f"Timeframes aligned {_bias(score).replace('_', ' ')}."
    return f"Leaning {_bias(score).replace('_', ' ')}, without full agreement."
