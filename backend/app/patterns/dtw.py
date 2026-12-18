"""Dynamic Time Warping, vectorised over many candidates at once.

DTW compares the *shape* of two price paths while allowing small stretches in
time (a pattern that took 20 bars can match one that took 23). The
Sakoe-Chiba band limits how far it may stretch.
"""
from __future__ import annotations

import numpy as np


def znorm(x: np.ndarray, axis: int = -1) -> np.ndarray:
    """Scale each series to mean 0, std 1 so only the shape matters."""
    mu = x.mean(axis=axis, keepdims=True)
    sd = x.std(axis=axis, keepdims=True)
    return (x - mu) / np.where(sd < 1e-12, 1.0, sd)


def dtw_batch(query: np.ndarray, candidates: np.ndarray, band: int) -> np.ndarray:
    """DTW distance between `query` (L,) and each row of `candidates` (N, L).

    Uses squared point costs; returns sqrt of the accumulated cost.
    """
    q = np.asarray(query, dtype=float)
    c = np.asarray(candidates, dtype=float)
    n, L = c.shape
    if q.shape != (L,):
        raise ValueError("query and candidates must have the same length")
    band = max(0, int(band))
    inf = np.inf
    prev = np.full((n, L + 1), inf)
    prev[:, 0] = 0.0
    for i in range(1, L + 1):
        cur = np.full((n, L + 1), inf)
        lo, hi = max(1, i - band), min(L, i + band)
        qi = q[i - 1]
        for j in range(lo, hi + 1):
            cost = (qi - c[:, j - 1]) ** 2
            best = np.minimum(np.minimum(prev[:, j], cur[:, j - 1]), prev[:, j - 1])
            cur[:, j] = cost + best
        prev = cur
    return np.sqrt(prev[:, L])


def dtw_reference(a, b, band: int) -> float:
    """Slow, obvious implementation used only to test dtw_batch."""
    L = len(a)
    D = np.full((L + 1, L + 1), np.inf)
    D[0, 0] = 0
    for i in range(1, L + 1):
        for j in range(max(1, i - band), min(L, i + band) + 1):
            D[i, j] = (a[i - 1] - b[j - 1]) ** 2 + min(D[i - 1, j], D[i, j - 1], D[i - 1, j - 1])
    return float(np.sqrt(D[L, L]))
