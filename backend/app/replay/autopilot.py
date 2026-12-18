"""Autopilot backtest: let the pattern search make the calls through history.

At each step (as of the replay clock, so no lookahead):
  1. run the DTW pattern search (optionally same-regime only);
  2. if it has enough matches and leans far enough from 50%, log a prediction
     with its suggested p_up — optionally corrected by calibration learned ONLY
     from autopilot calls already graded before the clock (self-improving, out-of-sample);
  3. step the clock forward; due predictions are graded automatically.

Runs in a background thread; poll `status()` for progress. While it runs, the
session is locked so manual steps can't interleave.
"""
from __future__ import annotations

import math
import threading
import time
import traceback
import uuid
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone

from ..data.timeframes import Timeframe
from ..patterns.search import find_similar
from .calibration import recalibrate
from .engine import ReplayEngine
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


@dataclass
class AutopilotJob:
    session_id: str
    params: AutopilotParams
    steps_total: int
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    status: str = "running"           # running | done | stopped | error
    steps_done: int = 0
    calls: int = 0
    skipped_no_lean: int = 0
    skipped_closed: int = 0
    calibrated_calls: int = 0
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None
    clock: datetime | None = None
    error: str | None = None
    _stop: threading.Event = field(default_factory=threading.Event, repr=False)


_jobs: dict[str, AutopilotJob] = {}
_lock = threading.Lock()


def running_job_for(session_id: str) -> AutopilotJob | None:
    with _lock:
        return next((j for j in _jobs.values()
                     if j.session_id == session_id and j.status == "running"), None)


def start(engine: ReplayEngine, session_id: str, params: AutopilotParams,
          background: bool = True) -> AutopilotJob:
    s = engine.repo.get_session(session_id)
    if running_job_for(session_id):
        raise ValueError("Autopilot is already running on this session")
    if s.clock >= s.end:
        raise ValueError("This session has already reached its end")
    step = s.step_timeframe.delta * params.step_bars
    total = min(params.max_steps, math.ceil((s.end - s.clock) / step))
    job = AutopilotJob(session_id=session_id, params=params, steps_total=total, clock=s.clock)
    with _lock:
        _jobs[job.id] = job
    if background:
        threading.Thread(target=_run, args=(engine, job), daemon=True, name=f"autopilot-{job.id}").start()
    else:
        _run(engine, job)
    return job


def stop(job_id: str) -> AutopilotJob:
    job = get(job_id)
    job._stop.set()
    return job


def get(job_id: str) -> AutopilotJob:
    with _lock:
        if job_id not in _jobs:
            raise LookupError(f"No autopilot job {job_id}")
        return _jobs[job_id]


def status(engine: ReplayEngine, job: AutopilotJob) -> dict:
    d = {f.name: getattr(job, f.name) for f in fields(job)
         if not f.name.startswith("_") and f.name != "params"}
    d["params"] = asdict(job.params) | {"timeframe": job.params.timeframe.value,
                                       "strategy": job.params.label()}
    d["progress"] = round(job.steps_done / job.steps_total, 3) if job.steps_total else 1.0
    preds = [p for p in engine.repo.list_predictions(job.session_id) if TAG in p.tags]
    d["score"] = score(preds)
    return d


def _run(engine: ReplayEngine, job: AutopilotJob) -> None:
    p = job.params
    strategy_tag = f"strategy:{p.label()}"
    try:
        while not job._stop.is_set() and job.steps_done < job.steps_total:
            s = engine.repo.get_session(job.session_id)
            if s.clock >= s.end:
                break
            r = find_similar(engine.gate, s.clock, s.pair, p.timeframe, window=p.window,
                             horizon=p.horizon, k=p.k, regime_filter=p.regime_filter)
            dist = r.distribution
            lean_ok = r.suggested_p_up is not None and abs(r.suggested_p_up - 0.5) >= p.min_lean
            edge_ok = True
            if p.require_edge and dist.get("p_up_ci95") and r.baseline.get("p_up") is not None:
                lo, hi = dist["p_up_ci95"]
                edge_ok = not (lo <= r.baseline["p_up"] <= hi)
            if len(r.matches) >= p.min_matches and lean_ok and edge_ok:
                p_up = r.suggested_p_up
                tags = [TAG, strategy_tag]
                if p.use_calibration:
                    # learned only from autopilot calls graded before the clock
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
                        job.calls += 1
                        job.calibrated_calls += "calibrated" in tags
                    except ValueError as e:
                        if "closed" in str(e):
                            job.skipped_closed += 1
                        # horizon past session end etc.: just skip this step
                else:
                    job.skipped_no_lean += 1
            else:
                job.skipped_no_lean += 1
            s, _ = engine.step(s.id, p.step_bars)
            job.clock = s.clock
            job.steps_done += 1
            time.sleep(0)  # let API threads in
        job.status = "stopped" if job._stop.is_set() else "done"
    except Exception as e:  # surface the problem in the UI instead of dying silently
        job.status = "error"
        job.error = f"{type(e).__name__}: {e}"
        traceback.print_exc()
    finally:
        job.finished_at = datetime.now(timezone.utc)
