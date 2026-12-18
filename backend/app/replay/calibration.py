"""Calibration tracking: are your probabilities honest, and how do you fix them?

- reliability curve: predicted p_up vs how often price actually went up, per bin
- ECE: average gap between what you said and what happened (0 = perfect)
- Brier decomposition: Brier ≈ reliability − resolution + uncertainty
    reliability (lower is better): how far your numbers are from reality
    resolution  (higher is better): how much your calls separate ups from downs
- rolling Brier: are you getting better or worse over time?
- Platt recalibration: learns `calibrated = σ(a·logit(p) + b)` from past results.
  a < 1 means you're overconfident; it squeezes future calls towards 50%.

Anti-lookahead: pass `as_of` and only predictions already graded by then are used.
"""
from __future__ import annotations

import math
from datetime import datetime

import numpy as np

from .models import Prediction, Status

MIN_FOR_FIT = 30
PRIOR = 10.0  # ridge strength pulling the fit towards "no change" (a=1, b=0)


def graded(predictions: list[Prediction], as_of: datetime | None = None,
           tag: str | None = None, pair: str | None = None) -> list[Prediction]:
    out = [p for p in predictions if p.status is Status.RESOLVED and p.went_up is not None]
    if as_of is not None:
        out = [p for p in out if p.resolve_at is not None and p.resolve_at <= as_of]
    if tag:
        out = [p for p in out if tag in p.tags]
    if pair:
        out = [p for p in out if p.pair == pair.upper()]
    return sorted(out, key=lambda p: p.resolve_at)


def calibration_report(predictions: list[Prediction], as_of: datetime | None = None,
                       tag: str | None = None, pair: str | None = None,
                       bins: int = 10, rolling: int = 50) -> dict:
    ps = graded(predictions, as_of, tag, pair)
    out: dict = {"count": len(ps), "filters": {"as_of": as_of, "tag": tag, "pair": pair}}
    if not ps:
        return out | {"note": "No graded predictions match."}

    f = np.array([p.p_up for p in ps])
    y = np.array([1.0 if p.went_up else 0.0 for p in ps])
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(f, edges[1:-1]), 0, bins - 1)

    curve, rel, res = [], 0.0, 0.0
    base = y.mean()
    for k in range(bins):
        m = idx == k
        n = int(m.sum())
        if not n:
            continue
        fk, ok = f[m].mean(), y[m].mean()
        lo, hi = _wilson(int(y[m].sum()), n)
        curve.append({"bin": f"{edges[k]:.1f}-{edges[k + 1]:.1f}", "count": n,
                      "avg_p_up": round(float(fk), 3), "actual_up": round(float(ok), 3),
                      "ci95": [round(lo, 3), round(hi, 3)]})
        rel += n * (fk - ok) ** 2
        res += n * (ok - base) ** 2
    N = len(f)
    brier = float(((f - y) ** 2).mean())
    conf = np.maximum(f, 1 - f)
    hit = ((f >= 0.5) == (y == 1)).astype(float)

    out |= {
        "brier": round(brier, 4),
        "brier_skill": round(1 - brier / 0.25, 3),
        "ece": round(sum(c["count"] * abs(c["avg_p_up"] - c["actual_up"]) for c in curve) / N, 4),
        "decomposition": {"reliability": round(rel / N, 4), "resolution": round(res / N, 4),
                          "uncertainty": round(float(base * (1 - base)), 4)},
        "avg_confidence": round(float(conf.mean()), 3),
        "hit_rate": round(float(hit.mean()), 3),
        "overconfidence": round(float(conf.mean() - hit.mean()), 3),
        "reliability_curve": curve,
        "rolling_brier": _rolling(ps, f, y, rolling),
        "recalibration": fit_platt(f, y).as_dict(),
    }
    out["verdict"] = _verdict(out)
    return out


class PlattMap:
    def __init__(self, a: float = 1.0, b: float = 0.0, n: int = 0, fitted: bool = False):
        self.a, self.b, self.n, self.fitted = a, b, n, fitted

    def __call__(self, p: float) -> float:
        p = min(max(p, 1e-4), 1 - 1e-4)
        z = self.a * math.log(p / (1 - p)) + self.b
        return round(min(0.99, max(0.01, 1 / (1 + math.exp(-z)))), 3)

    def as_dict(self) -> dict:
        d = {"a": round(self.a, 3), "b": round(self.b, 3), "fitted_on": self.n, "fitted": self.fitted}
        if not self.fitted:
            d["note"] = f"Needs {MIN_FOR_FIT}+ graded predictions; using no adjustment."
        elif self.a < 0.9:
            d["note"] = "a < 1: past calls were overconfident, so new ones are pulled towards 50%."
        elif self.a > 1.1:
            d["note"] = "a > 1: past calls were underconfident, so new ones are pushed away from 50%."
        else:
            d["note"] = "Close to no adjustment: probabilities look reasonably honest."
        d["examples"] = {str(p): self(p) for p in (0.3, 0.4, 0.6, 0.7, 0.8)}
        return d


def fit_platt(f: np.ndarray, y: np.ndarray) -> PlattMap:
    n = len(f)
    if n < MIN_FOR_FIT:
        return PlattMap(n=n)
    x = np.log(np.clip(f, 1e-4, 1 - 1e-4) / (1 - np.clip(f, 1e-4, 1 - 1e-4)))
    a, b = 1.0, 0.0
    for _ in range(50):  # Newton steps on penalised log-loss
        p = 1 / (1 + np.exp(-(a * x + b)))
        g_a = ((p - y) * x).sum() + PRIOR * (a - 1)
        g_b = (p - y).sum() + PRIOR * b
        w = p * (1 - p)
        H = np.array([[(w * x * x).sum() + PRIOR, (w * x).sum()],
                      [(w * x).sum(), w.sum() + PRIOR]])
        step = np.linalg.solve(H, [g_a, g_b])
        a, b = a - step[0], b - step[1]
        if np.abs(step).max() < 1e-8:
            break
    return PlattMap(float(a), float(b), n, True)


def recalibrate(predictions: list[Prediction], p_up: float, as_of: datetime | None = None,
                tag: str | None = None, pair: str | None = None) -> dict:
    ps = graded(predictions, as_of, tag, pair)
    f = np.array([p.p_up for p in ps])
    y = np.array([1.0 if p.went_up else 0.0 for p in ps])
    m = fit_platt(f, y)
    return {"raw_p_up": p_up, "calibrated_p_up": m(p_up), "map": m.as_dict()}


def _rolling(ps, f, y, window: int) -> list[dict]:
    if len(ps) < window:
        return []
    sq = (f - y) ** 2
    csum = np.r_[0, np.cumsum(sq)]
    step = max(1, (len(ps) - window) // 40)  # at most ~40 points for charting
    return [{"time": ps[i - 1].resolve_at, "brier": round(float((csum[i] - csum[i - window]) / window), 4)}
            for i in range(window, len(ps) + 1, step)]


def _verdict(r: dict) -> str:
    if r["count"] < 50:
        return f"Only {r['count']} graded calls — too few to judge calibration reliably."
    oc = r["overconfidence"]
    skill = r["brier_skill"]
    parts = []
    parts.append("beating a coin flip" if skill > 0.02 else
                 "no better than a coin flip" if skill > -0.02 else "worse than a coin flip")
    if oc > 0.05:
        parts.append(f"overconfident by {oc:.0%} on average")
    elif oc < -0.05:
        parts.append(f"underconfident by {-oc:.0%} on average")
    else:
        parts.append("confidence roughly matches results on average")
    text = "You are " + " and ".join(parts) + "."
    if r["ece"] > 0.06:
        worst = max(r["reliability_curve"], key=lambda c: c["count"] * abs(c["avg_p_up"] - c["actual_up"]))
        text += (f" But some confidence levels are off (ECE {r['ece']:.2f}): calls around "
                 f"{worst['avg_p_up']:.0%} came true {worst['actual_up']:.0%} of the time. "
                 "A simple correction can't fix uneven errors like this; check which setups sit in that range.")
    return text


def _wilson(k: int, n: int, z: float = 1.96):
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h
