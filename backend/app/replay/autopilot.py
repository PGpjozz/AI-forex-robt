"""Autopilot backtest: let the pattern search make the calls through history.

At each step (as of the replay clock, so no lookahead):
  1. run the DTW pattern search (optionally same-regime only);
  2. if it has enough matches and leans far enough from 50%, log a prediction
     with its suggested p_up — optionally corrected by calibration learned ONLY
     from autopilot calls already graded before the clock (self-improving, out-of-sample);
  3. step the clock forward; due predictions are graded automatically.

Runs in chunks: each call does as many steps as fit in a time budget and returns
progress, so it works on serverless hosts (Vercel) as well as locally. Results are
identical however the run is split into chunks (tested).
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass

from ..data.timeframes import Timeframe
from ..patterns.search import find_similar
from .calibration import recalibrate
from .engine import ReplayEngine
from .models import Prediction
from .scoring import score

TAG = "autopilot"


@dataclass
class AutopilotParams:
    timeframe: Timeframe = Timeframe.H1
    window: int = 48
    horizon: int = 12
    k: int = 30
    step_bars: int = 6
    min_matches: int = 20
    min_lean: float = 0.05            # |p_up - 0.5| needed to make a call
    regime_filter: bool = False
    require_edge: bool = False        # only call when the 95% range excludes the baseline
    use_calibration: bool = True      # self-correct from earlier graded autopilot calls
    max_steps: int = 2000

    def label(self) -> str:
        parts = [f"w{self.window}", f"h{self.horizon}"]
        if self.regime_filter:
            parts.append("regime")
        if self.require_edge:
            parts.append("edge")
        return "dtw-" + "-".join(parts)


def run_chunk(engine: ReplayEngine, session_id: str, params: AutopilotParams,
              budget_seconds: float = 20.0, max_steps: int | None = None) -> dict:
    """Advance the autopilot until the session ends, the time budget is used, or max_steps."""
    p = params
    strategy_tag = f"strategy:{p.label()}"
    s = engine.repo.get_session(session_id)
    if s.clock >= s.end:
        raise ValueError("This session has already reached its end")
    deadline = time.monotonic() + budget_seconds
    out = {"steps": 0, "calls": 0, "calibrated_calls": 0, "skipped_closed": 0, "skipped_no_lean": 0}
    limit = min(max_steps or p.max_steps, p.max_steps)

    while out["steps"] < limit and s.clock < s.end and time.monotonic() < deadline:
        r = find_similar(engine.gate, s.clock, s.pair, p.timeframe, window=p.window,
                         horizon=p.horizon, k=p.k, regime_filter=p.regime_filter)
        dist = r.distribution
        lean_ok = r.suggested_p_up is not None and abs(r.suggested_p_up - 0.5) >= p.min_lean
        edge_ok = True
        if p.require_edge and dist.get("p_up_ci95") and r.baseline.get("p_up") is not None:
            lo, hi = dist["p_up_ci95"]
            edge_ok = not (lo <= r.baseline["p_up"] <= hi)
        made = closed = False
        if len(r.matches) >= p.min_matches and lean_ok and edge_ok:
            p_up = r.suggested_p_up
            tags = [TAG, strategy_tag]
            if p.use_calibration:
                # learned only from this strategy's calls graded before the clock
                adj = recalibrate(engine.repo.list_predictions(), p_up, as_of=s.clock,
                                  tag=strategy_tag, pair=s.pair)
                if adj["map"]["fitted"]:
                    p_up = adj["calibrated_p_up"]
                    tags.append("calibrated")
            p_up = min(0.95, max(0.05, p_up))
            if abs(p_up - 0.5) >= 0.01:
                try:
                    engine.predict(s.id, p.timeframe, p.horizon, p_up,
                                   rationale=(f"Autopilot: {len(r.matches)} matches, "
                                              f"{dist.get('p_up', 0):.0%} went up vs "
                                              f"{r.baseline.get('p_up', 0):.0%} baseline"),
                                   tags=tags)
                    made = True
                    out["calls"] += 1
                    out["calibrated_calls"] += "calibrated" in tags
                except ValueError as e:
                    if "closed" in str(e):
                        closed = True
                        out["skipped_closed"] += 1
        if not made and not closed:
            out["skipped_no_lean"] += 1
        s, _ = engine.step(s.id, p.step_bars)
        out["steps"] += 1

    preds = [x for x in engine.repo.list_predictions(session_id) if TAG in x.tags]
    return out | {
        "clock": s.clock, "end": s.end, "finished": s.clock >= s.end,
        "strategy": p.label(), "params": asdict(p) | {"timeframe": p.timeframe.value},
        "totals": _totals(preds),
        "score": score(preds),
    }


def _totals(preds: list[Prediction]) -> dict:
    return {"calls": len(preds), "calibrated_calls": sum("calibrated" in x.tags for x in preds)}
