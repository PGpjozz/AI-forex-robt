"""Cross-pair correlation, correlation breakdowns, lead-lag, and currency exposure.

All prices come through the time gate at `as_of`. Returns are aligned on candle
close time, so pairs are only compared on candles that closed together.
"""
from __future__ import annotations

from datetime import datetime
from itertools import combinations

import numpy as np
import pandas as pd

from ..data.time_gate import TimeGate
from ..data.timeframes import Timeframe

BREAKDOWN_DELTA = 0.4   # recent vs long-run correlation change that counts as a breakdown
CORRELATED = 0.7


def aligned_returns(gate: TimeGate, as_of: datetime, pairs: list[str],
                    timeframe: Timeframe | str, lookback: int) -> pd.DataFrame:
    cols = {}
    for pair in pairs:
        bars = gate.get_data_as_of(as_of, pair, timeframe, lookback=lookback + 1)
        s = pd.Series(np.log(bars["close"].to_numpy(float)), index=bars["close_time"])
        cols[pair] = s.diff()
    return pd.DataFrame(cols).dropna()


def correlation_report(gate: TimeGate, as_of: datetime, pairs: list[str],
                       timeframe: Timeframe | str = Timeframe.H1,
                       window: int = 500, recent: int = 50, max_lag: int = 3) -> dict:
    pairs = [p.upper() for p in dict.fromkeys(pairs)]
    if len(pairs) < 2:
        raise ValueError("Need at least two pairs")
    rets = aligned_returns(gate, as_of, pairs, timeframe, window)
    out = {"as_of": as_of, "timeframe": Timeframe(timeframe).value, "pairs": pairs,
           "aligned_bars": len(rets), "notes": []}
    if len(rets) < max(30, recent):
        out["notes"].append("Not enough overlapping candles to measure correlation.")
        return out

    long_c = rets.corr()
    recent_c = rets.tail(recent).corr()
    out["matrix"] = _round_matrix(long_c)
    out["matrix_recent"] = _round_matrix(recent_c)

    rows = []
    for a, b in combinations(pairs, 2):
        lc, rc = float(long_c.loc[a, b]), float(recent_c.loc[a, b])
        lag, lag_c = _lead_lag(rets[a], rets[b], max_lag)
        row = {"a": a, "b": b, "corr": round(lc, 3), "corr_recent": round(rc, 3),
               "breakdown": abs(rc - lc) >= BREAKDOWN_DELTA}
        if lag != 0 and abs(lag_c) > abs(lc) + 0.1:
            leader, follower = (a, b) if lag > 0 else (b, a)
            row["lead_lag"] = {"leader": leader, "follower": follower, "bars": abs(lag),
                               "corr_at_lag": round(lag_c, 3)}
        rows.append(row)
        if row["breakdown"]:
            out["notes"].append(f"{a}/{b}: correlation moved from {lc:+.2f} to {rc:+.2f} recently.")
    out["pairs_detail"] = rows
    return out


def _lead_lag(a: pd.Series, b: pd.Series, max_lag: int) -> tuple[int, float]:
    """Positive lag k means a's return k bars ago correlates with b's return now (a leads)."""
    best_k, best = 0, float(a.corr(b))
    for k in range(1, max_lag + 1):
        for lag, c in ((k, a.shift(k).corr(b)), (-k, b.shift(k).corr(a))):
            if pd.notna(c) and abs(c) > abs(best):
                best_k, best = lag, float(c)
    return best_k, best


def _round_matrix(m: pd.DataFrame) -> dict:
    return {r: {c: round(float(m.loc[r, c]), 3) for c in m.columns} for r in m.index}


# ---- exposure ----------------------------------------------------------------------

def currency_exposure(positions: list[dict], correlation: dict | None = None) -> dict:
    """positions: [{"pair": "EURUSD", "direction": "up"|"down", "size": 1.0}, ...]

    Buying EURUSD = long EUR, short USD. Adds up exposure per currency and warns
    when several positions are really the same bet.
    """
    per_ccy: dict[str, float] = {}
    for p in positions:
        pair = p["pair"].upper()
        if len(pair) != 6:
            raise ValueError(f"Expected a 6-letter pair like EURUSD, got {pair}")
        sign = 1 if p["direction"] == "up" else -1
        size = float(p.get("size", 1.0))
        base, quote = pair[:3], pair[3:]
        per_ccy[base] = per_ccy.get(base, 0) + sign * size
        per_ccy[quote] = per_ccy.get(quote, 0) - sign * size

    total = sum(abs(float(p.get("size", 1.0))) for p in positions) or 1.0
    warnings = [f"{c}: net {'long' if v > 0 else 'short'} {abs(v):g} across positions "
                f"({abs(v) / total:.0%} of total size)"
                for c, v in sorted(per_ccy.items(), key=lambda kv: -abs(kv[1]))
                if abs(v) >= 2 and abs(v) / total >= 0.75]

    if correlation and "matrix" in correlation:
        m = correlation["matrix"]
        for x, y in combinations(positions, 2):
            a, b = x["pair"].upper(), y["pair"].upper()
            c = m.get(a, {}).get(b)
            if c is None:
                continue
            same_dir = (x["direction"] == y["direction"])
            if abs(c) >= CORRELATED and (c > 0) == same_dir:
                warnings.append(f"{a} {x['direction']} and {b} {y['direction']} are effectively "
                                f"the same bet (correlation {c:+.2f}).")
    return {"by_currency": {k: round(v, 3) for k, v in sorted(per_ccy.items())},
            "warnings": warnings}
