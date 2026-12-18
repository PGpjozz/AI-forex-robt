"""Scores for the prediction journal.

Brier score: mean of (p_up - outcome)^2. 0 is perfect; 0.25 is what you get
by always saying 50%. Below 0.25 means real skill. Calibration checks that
your "70% sure" calls come true about 70% of the time.
"""
from __future__ import annotations

import math
from collections import defaultdict

from .models import Prediction, Status

BUCKETS = [(0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.0001)]


def score(predictions: list[Prediction]) -> dict:
    graded = [p for p in predictions if p.status is Status.RESOLVED]
    out = {
        "total": len(predictions),
        "open": sum(p.status is Status.OPEN for p in predictions),
        "void": sum(p.status is Status.VOID for p in predictions),
        "resolved": len(graded),
    }
    if not graded:
        return out | {"note": "No resolved predictions yet — step the replay forward."}

    ys = [1.0 if p.went_up else 0.0 for p in graded]
    brier = sum((p.p_up - y) ** 2 for p, y in zip(graded, ys)) / len(graded)
    logloss = -sum(y * math.log(p.p_up) + (1 - y) * math.log(1 - p.p_up)
                   for p, y in zip(graded, ys)) / len(graded)
    pips = [p.return_pips for p in graded]

    out |= {
        "hit_rate": round(_hit_rate(graded), 3),
        "brier": round(brier, 4),
        "brier_baseline": 0.25,
        "brier_skill": round(1 - brier / 0.25, 3),  # >0 beats coin-flip
        "log_loss": round(logloss, 4),
        "total_pips": round(sum(pips), 1),
        "avg_pips": round(sum(pips) / len(pips), 1),
        "outcomes": _count(p.outcome.value for p in graded),
        "calibration": calibration(graded),
        "by_tag": _by_tag(graded),
        "small_sample_warning": len(graded) < 50,
    }
    return out


def calibration(graded: list[Prediction]) -> list[dict]:
    rows = []
    for lo, hi in BUCKETS:
        ps = [p for p in graded if lo <= p.confidence < hi]
        if ps:
            rows.append({
                "bucket": f"{lo:.0%}-{min(hi, 1):.0%}",
                "count": len(ps),
                "avg_confidence": round(sum(p.confidence for p in ps) / len(ps), 3),
                "hit_rate": round(_hit_rate(ps), 3),
            })
    return rows


def _hit_rate(ps: list[Prediction]) -> float:
    return sum((p.p_up >= 0.5) == p.went_up for p in ps) / len(ps)


def _count(items) -> dict:
    d: dict = defaultdict(int)
    for i in items:
        d[i] += 1
    return dict(d)


def _by_tag(graded: list[Prediction]) -> dict:
    groups: dict[str, list[Prediction]] = defaultdict(list)
    for p in graded:
        for t in p.tags:
            groups[t].append(p)
    return {t: {"count": len(ps), "hit_rate": round(_hit_rate(ps), 3),
                "total_pips": round(sum(p.return_pips for p in ps), 1)}
            for t, ps in sorted(groups.items())}
