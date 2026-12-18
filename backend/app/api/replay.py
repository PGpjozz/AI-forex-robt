"""Replay "time machine" + prediction journal endpoints."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..data.timeframes import Timeframe
from ..replay import autopilot
from ..replay.engine import ReplayEngine
from ..replay.models import Prediction, ReplaySession
from ..replay.scoring import score

router = APIRouter(prefix="/replay", tags=["replay"])
_engine: ReplayEngine | None = None


def set_engine(engine: ReplayEngine) -> None:
    global _engine
    _engine = engine


def get_engine() -> ReplayEngine:
    if _engine is None:
        raise RuntimeError("Replay engine not configured")
    return _engine


class SessionIn(BaseModel):
    pair: str
    start: datetime
    end: datetime
    step_timeframe: Timeframe = Timeframe.H1
    name: str = ""


class StepIn(BaseModel):
    bars: int = Field(1, ge=1, le=10_000)


class JumpIn(BaseModel):
    to: datetime


class PredictionIn(BaseModel):
    timeframe: Timeframe = Timeframe.H1
    horizon_bars: int = Field(..., ge=1, le=1000)
    p_up: float = Field(..., ge=0.01, le=0.99, description="Probability price is higher at the horizon")
    target: float | None = None
    stop: float | None = None
    rationale: str = ""
    tags: list[str] = []


def _session_out(s: ReplaySession) -> dict:
    return asdict(s)


def _pred_out(p: Prediction) -> dict:
    d = asdict(p)
    d["direction"], d["confidence"] = p.direction, p.confidence
    return d


def _not_on_autopilot(sid: str) -> None:
    if autopilot.running_job_for(sid):
        raise HTTPException(409, "Autopilot is running on this session. Stop it first.")


def _bad_request(fn):
    try:
        return fn()
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/sessions")
def create_session(body: SessionIn, eng: ReplayEngine = Depends(get_engine)):
    return _session_out(_bad_request(lambda: eng.create_session(
        body.pair, body.start, body.end, body.step_timeframe, body.name)))


@router.get("/sessions")
def list_sessions(eng: ReplayEngine = Depends(get_engine)):
    return [_session_out(s) for s in eng.repo.list_sessions()]


@router.get("/sessions/{sid}")
def get_session(sid: str, eng: ReplayEngine = Depends(get_engine)):
    return _session_out(_bad_request(lambda: eng.repo.get_session(sid)))


@router.get("/sessions/{sid}/candles")
def candles(sid: str, timeframe: Timeframe = Timeframe.H1, lookback: int = 300,
            eng: ReplayEngine = Depends(get_engine)):
    df = _bad_request(lambda: eng.view(sid, timeframe, lookback))
    return [{"time": int(r.open_time.timestamp()), "open": r.open, "high": r.high,
             "low": r.low, "close": r.close, "volume": r.volume}
            for r in df.itertuples(index=False)]


@router.post("/sessions/{sid}/step")
def step(sid: str, body: StepIn, eng: ReplayEngine = Depends(get_engine)):
    _not_on_autopilot(sid)
    s, resolved = _bad_request(lambda: eng.step(sid, body.bars))
    return {"session": _session_out(s), "resolved": [_pred_out(p) for p in resolved]}


@router.post("/sessions/{sid}/jump")
def jump(sid: str, body: JumpIn, eng: ReplayEngine = Depends(get_engine)):
    _not_on_autopilot(sid)
    s, resolved = _bad_request(lambda: eng.jump_to(sid, body.to))
    return {"session": _session_out(s), "resolved": [_pred_out(p) for p in resolved]}


@router.post("/sessions/{sid}/predictions")
def predict(sid: str, body: PredictionIn, eng: ReplayEngine = Depends(get_engine)):
    _not_on_autopilot(sid)
    return _pred_out(_bad_request(lambda: eng.predict(
        sid, body.timeframe, body.horizon_bars, body.p_up, body.target, body.stop,
        body.rationale, body.tags)))


@router.get("/sessions/{sid}/predictions")
def predictions(sid: str, eng: ReplayEngine = Depends(get_engine)):
    return [_pred_out(p) for p in eng.repo.list_predictions(sid)]


@router.get("/sessions/{sid}/score")
def session_score(sid: str, eng: ReplayEngine = Depends(get_engine)):
    _bad_request(lambda: eng.repo.get_session(sid))
    return score(eng.repo.list_predictions(sid))


@router.get("/score")
def overall_score(eng: ReplayEngine = Depends(get_engine)):
    return score(eng.repo.list_predictions())


# ---- autopilot -----------------------------------------------------------------------

class AutopilotIn(BaseModel):
    timeframe: Timeframe = Timeframe.H1
    window: int = Field(48, ge=5, le=500)
    horizon: int = Field(12, ge=1, le=500)
    k: int = Field(30, ge=5, le=200)
    step_bars: int = Field(6, ge=1, le=500)
    min_matches: int = Field(20, ge=1, le=200)
    min_lean: float = Field(0.05, ge=0.0, le=0.45)
    regime_filter: bool = False
    require_edge: bool = False
    use_calibration: bool = True
    max_steps: int = Field(2000, ge=1, le=20_000)


@router.post("/sessions/{sid}/autopilot")
def start_autopilot(sid: str, body: AutopilotIn, eng: ReplayEngine = Depends(get_engine)):
    params = autopilot.AutopilotParams(**body.model_dump())
    job = _bad_request(lambda: autopilot.start(eng, sid, params))
    return autopilot.status(eng, job)


@router.get("/sessions/{sid}/autopilot")
def session_autopilot(sid: str, eng: ReplayEngine = Depends(get_engine)):
    job = autopilot.running_job_for(sid)
    return autopilot.status(eng, job) if job else None


@router.get("/autopilot/{job_id}")
def autopilot_status(job_id: str, eng: ReplayEngine = Depends(get_engine)):
    return autopilot.status(eng, _bad_request(lambda: autopilot.get(job_id)))


@router.post("/autopilot/{job_id}/stop")
def autopilot_stop(job_id: str, eng: ReplayEngine = Depends(get_engine)):
    return autopilot.status(eng, _bad_request(lambda: autopilot.stop(job_id)))
