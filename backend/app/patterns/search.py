"""Historical pattern similarity search + outcome distributions.

Question it answers: "the last N candles look like *this* — when the market
looked like this before, what happened over the next H candles?"

Anti-lookahead: history comes from the time gate at `as_of`, and a past match
is only used if its whole outcome window (H candles after it) had closed by
`as_of`. Matches may not overlap the current window either.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import datetime

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from ..analysis.regime import regime_series
from ..data.time_gate import TimeGate
from ..data.timeframes import Timeframe
from ..markets import pip_size
from .dtw import dtw_batch, znorm

PRIOR_STRENGTH = 20  # how many "virtual" baseline samples the suggested p_up is shrunk towards


@dataclass
class Match:
    start_time: datetime
    end_time: datetime
    distance: float
    forward_pips: list[float]    # close-to-close move after h = 1..H candles
    mfe_pips: float              # best upward excursion within H candles
    mae_pips: float              # worst downward excursion within H candles
    path_pips: list[float]       # window + forward, relative to the match's last close (for overlays)
    regime_trend: str | None = None
    regime_vol: str | None = None


@dataclass
class SearchResult:
    pair: str
    timeframe: str
    as_of: datetime
    window: int
    horizon: int
    candidates_searched: int
    query_path_pips: list[float]
    matches: list[Match] = field(default_factory=list)
    distribution: dict = field(default_factory=dict)
    baseline: dict = field(default_factory=dict)
    per_horizon: list[dict] = field(default_factory=list)
    suggested_p_up: float | None = None
    regime: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def find_similar(
    gate: TimeGate,
    as_of: datetime,
    pair: str,
    timeframe: Timeframe | str = Timeframe.H1,
    window: int = 48,
    horizon: int = 12,
    k: int = 30,
    band_frac: float = 0.1,
    history_bars: int = 20_000,
    prefilter: int = 1_000,
    regime_filter: bool = False,
) -> SearchResult:
    tf = Timeframe(timeframe)
    if window < 5 or horizon < 1 or k < 1:
        raise ValueError("window >= 5, horizon >= 1 and k >= 1 required")

    bars = gate.get_data_as_of(as_of, pair, tf, lookback=history_bars + window)
    pip = pip_size(pair)
    close = bars["close"].to_numpy(float)
    high = bars["high"].to_numpy(float)
    low = bars["low"].to_numpy(float)
    times_open = bars["open_time"].to_list()
    times_close = bars["close_time"].to_list()
    n = len(close)

    result = SearchResult(pair=pair, timeframe=tf.value, as_of=as_of, window=window,
                          horizon=horizon, candidates_searched=0, query_path_pips=[])
    if n < window:
        result.notes.append("Not enough history for the query window.")
        return result
    result.query_path_pips = _round(((close[n - window:] - close[-1]) / pip).tolist())

    # Candidate windows end at e. Outcome must be known (e + horizon <= n - 1) and
    # the window must not overlap the query (e <= n - 1 - window).
    e_max = n - 1 - max(horizon, window)
    first_e = window - 1
    if e_max < first_e:
        result.notes.append("Not enough history before the query to find matches.")
        return result

    logc = np.log(close)
    windows = sliding_window_view(logc, window)[: e_max - window + 2]  # rows end at first_e..e_max
    ends = np.arange(first_e, e_max + 1)
    keep = windows.std(axis=1) >= 1e-9

    reg = regime_series(bars)
    trend_arr, vol_arr = reg["trend"].to_numpy(object), reg["vol"].to_numpy(object)
    cur_trend, cur_vol = trend_arr[-1], vol_arr[-1]
    result.regime = {"trend": cur_trend, "vol": cur_vol, "filtered": False}
    if regime_filter:
        if cur_trend is None or cur_vol is None:
            result.notes.append("Regime unknown (not enough history) — searched without the filter.")
        else:
            keep &= (trend_arr[ends] == cur_trend) & (vol_arr[ends] == cur_vol)
            result.regime["filtered"] = True
    windows, ends = windows[keep], ends[keep]
    result.candidates_searched = len(ends)
    if len(ends) == 0:
        result.notes.append("No comparable history (flat, or nothing in the same regime).")
        return result

    q = znorm(logc[n - window:])
    cand = znorm(windows, axis=1)

    # Fast Euclidean pre-filter, then exact DTW on the shortlist.
    euclid = np.sqrt(((cand - q) ** 2).sum(axis=1))
    short = np.argsort(euclid)[: max(prefilter, k * 5)]
    band = max(1, int(round(window * band_frac)))
    dist = dtw_batch(q, cand[short], band)
    order = short[np.argsort(dist)]
    dist_sorted = np.sort(dist)

    chosen: list[tuple[int, float]] = []
    for idx, d in zip(order, dist_sorted):
        e = int(ends[idx])
        if all(abs(e - ce) >= window for ce, _ in chosen):  # non-overlapping matches only
            chosen.append((e, float(d)))
            if len(chosen) == k:
                break

    for e, d in chosen:
        fwd = (close[e + 1: e + horizon + 1] - close[e]) / pip
        path = (close[e - window + 1: e + horizon + 1] - close[e]) / pip
        result.matches.append(Match(
            start_time=times_open[e - window + 1].to_pydatetime(),
            end_time=times_close[e].to_pydatetime(),
            distance=round(d, 4),
            forward_pips=_round(fwd.tolist()),
            mfe_pips=round(float((high[e + 1: e + horizon + 1].max() - close[e]) / pip), 1),
            mae_pips=round(float((close[e] - low[e + 1: e + horizon + 1].min()) / pip), 1),
            path_pips=_round(path.tolist()),
            regime_trend=trend_arr[e], regime_vol=vol_arr[e],
        ))

    # Baseline: what happens after ANY window in the same history (no pattern).
    all_fwd = (close[ends + horizon] - close[ends]) / pip
    base_p = float((all_fwd > 0).mean())
    result.baseline = {"count": int(len(all_fwd)), "p_up": round(base_p, 3),
                       "mean_pips": round(float(all_fwd.mean()), 1),
                       "median_pips": round(float(np.median(all_fwd)), 1)}

    if not result.matches:
        result.notes.append("No matches found.")
        return result

    final = np.array([m.forward_pips[-1] for m in result.matches])
    dists = np.array([m.distance for m in result.matches])
    w = 1.0 / (dists + 1e-6)
    ups = int((final > 0).sum())
    m_n = len(final)
    lo, hi = _wilson(ups, m_n)
    result.distribution = {
        "count": m_n,
        "p_up": round(ups / m_n, 3),
        "p_up_ci95": [round(lo, 3), round(hi, 3)],
        "p_up_weighted": round(float((w * (final > 0)).sum() / w.sum()), 3),
        "edge_vs_baseline": round(ups / m_n - base_p, 3),
        "mean_pips": round(float(final.mean()), 1),
        "median_pips": round(float(np.median(final)), 1),
        "quantiles_pips": {f"p{q}": round(float(np.percentile(final, q)), 1)
                           for q in (10, 25, 50, 75, 90)},
        "avg_mfe_pips": round(float(np.mean([m.mfe_pips for m in result.matches])), 1),
        "avg_mae_pips": round(float(np.mean([m.mae_pips for m in result.matches])), 1),
    }
    fwd_matrix = np.array([m.forward_pips for m in result.matches])
    result.per_horizon = [
        {"h": h + 1, "p_up": round(float((fwd_matrix[:, h] > 0).mean()), 3),
         "median_pips": round(float(np.median(fwd_matrix[:, h])), 1),
         "p25_pips": round(float(np.percentile(fwd_matrix[:, h], 25)), 1),
         "p75_pips": round(float(np.percentile(fwd_matrix[:, h], 75)), 1)}
        for h in range(horizon)
    ]
    # Shrink towards the baseline so a handful of lucky matches can't produce 90%.
    shrunk = (ups + PRIOR_STRENGTH * base_p) / (m_n + PRIOR_STRENGTH)
    result.suggested_p_up = round(min(0.95, max(0.05, shrunk)), 3)

    if m_n < 20:
        result.notes.append(f"Only {m_n} matches — treat the statistics as weak.")
    if lo <= base_p <= hi:
        result.notes.append("Match outcomes are not clearly different from the baseline "
                            "(baseline inside the 95% interval) — likely no edge here.")
    return result


def _wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return centre - half, centre + half


def _round(xs: list[float]) -> list[float]:
    return [round(x, 1) for x in xs]
