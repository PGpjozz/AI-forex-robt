"""Cross-pair correlation, exposure and calibration endpoints."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..analysis.correlation import correlation_report, currency_exposure
from ..data import time_gate
from ..data.timeframes import Timeframe
from ..replay.calibration import calibration_report, recalibrate
from ..replay.engine import ReplayEngine
from .replay import get_engine

router = APIRouter(tags=["insights"])


def _as_of(as_of):
    as_of = as_of or datetime.now(timezone.utc)
    return as_of if as_of.tzinfo else as_of.replace(tzinfo=timezone.utc)


def _guard(fn):
    try:
        return fn()
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class Position(BaseModel):
    pair: str
    direction: Literal["up", "down"]
    size: float = Field(1.0, gt=0)


class ExposureIn(BaseModel):
    positions: list[Position]
    timeframe: Timeframe = Timeframe.H1
    as_of: datetime | None = None
    with_correlation: bool = True


# ---- correlation -------------------------------------------------------------------

@router.get("/analysis/correlation")
def correlation(pairs: list[str] = Query(..., min_length=2), timeframe: Timeframe = Timeframe.H1,
                as_of: datetime | None = None, window: int = Query(500, ge=50, le=20_000),
                recent: int = Query(50, ge=20, le=2_000)):
    return _guard(lambda: correlation_report(time_gate.current_gate(), _as_of(as_of), pairs,
                                             timeframe, window, recent))


@router.get("/replay/sessions/{sid}/correlation")
def replay_correlation(sid: str, pairs: list[str] = Query(..., min_length=1),
                       timeframe: Timeframe = Timeframe.H1, window: int = Query(500, ge=50),
                       eng: ReplayEngine = Depends(get_engine)):
    s = _guard(lambda: eng.repo.get_session(sid))
    return _guard(lambda: correlation_report(eng.gate, s.clock, [s.pair, *pairs], timeframe, window))


@router.post("/analysis/exposure")
def exposure(body: ExposureIn):
    positions = [p.model_dump() for p in body.positions]
    corr = None
    pairs = list(dict.fromkeys(p["pair"].upper() for p in positions))
    if body.with_correlation and len(pairs) >= 2:
        corr = _guard(lambda: correlation_report(time_gate.current_gate(), _as_of(body.as_of),
                                                 pairs, body.timeframe))
    return _guard(lambda: currency_exposure(positions, corr)) | (
        {"correlation": corr.get("matrix")} if corr else {})


# ---- calibration -------------------------------------------------------------------

@router.get("/calibration")
def calibration(as_of: datetime | None = None, tag: str | None = None, pair: str | None = None,
                bins: int = Query(10, ge=2, le=20), rolling: int = Query(50, ge=10, le=1000),
                eng: ReplayEngine = Depends(get_engine)):
    return calibration_report(eng.repo.list_predictions(), as_of, tag, pair, bins, rolling)


@router.get("/calibration/adjust")
def adjust(p_up: float = Query(..., ge=0.01, le=0.99), as_of: datetime | None = None,
           tag: str | None = None, pair: str | None = None,
           eng: ReplayEngine = Depends(get_engine)):
    return recalibrate(eng.repo.list_predictions(), p_up, as_of, tag, pair)


@router.get("/replay/sessions/{sid}/calibration")
def replay_calibration(sid: str, tag: str | None = None, eng: ReplayEngine = Depends(get_engine)):
    """Calibration using only predictions graded before this session's clock."""
    s = _guard(lambda: eng.repo.get_session(sid))
    return calibration_report(eng.repo.list_predictions(), s.clock, tag)


@router.get("/replay/sessions/{sid}/calibration/adjust")
def replay_adjust(sid: str, p_up: float = Query(..., ge=0.01, le=0.99), tag: str | None = None,
                  eng: ReplayEngine = Depends(get_engine)):
    s = _guard(lambda: eng.repo.get_session(sid))
    return recalibrate(eng.repo.list_predictions(), p_up, s.clock, tag)
