"""Regime + multi-timeframe confluence endpoints."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from ..analysis.confluence import DEFAULT_TFS, confluence
from ..analysis.regime import regime_at
from ..data import time_gate
from ..data.timeframes import Timeframe
from ..replay.engine import ReplayEngine
from .replay import get_engine

router = APIRouter(tags=["analysis"])


def _as_of(as_of: datetime | None) -> datetime:
    as_of = as_of or datetime.now(timezone.utc)
    return as_of if as_of.tzinfo else as_of.replace(tzinfo=timezone.utc)


def _clock(sid: str, eng: ReplayEngine):
    try:
        return eng.repo.get_session(sid)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


def _tfs(timeframes: list[Timeframe] | None) -> tuple:
    return tuple(timeframes) if timeframes else DEFAULT_TFS


def _guard(fn):
    try:
        return fn()
    except LookupError as e:
        raise HTTPException(404, str(e)) from e


@router.get("/analysis/regime")
def regime(pair: str, timeframe: Timeframe = Timeframe.H1, as_of: datetime | None = None):
    return _guard(lambda: regime_at(time_gate.current_gate(), _as_of(as_of), pair.upper(), timeframe))


@router.get("/analysis/confluence")
def mtf(pair: str, as_of: datetime | None = None,
        timeframes: list[Timeframe] | None = Query(None), with_patterns: bool = False):
    return confluence(time_gate.current_gate(), _as_of(as_of), pair.upper(),
                      _tfs(timeframes), with_patterns)


@router.get("/replay/sessions/{sid}/regime")
def replay_regime(sid: str, timeframe: Timeframe = Timeframe.H1,
                  eng: ReplayEngine = Depends(get_engine)):
    s = _clock(sid, eng)
    return _guard(lambda: regime_at(eng.gate, s.clock, s.pair, timeframe))


@router.get("/replay/sessions/{sid}/confluence")
def replay_mtf(sid: str, timeframes: list[Timeframe] | None = Query(None),
               with_patterns: bool = False, eng: ReplayEngine = Depends(get_engine)):
    s = _clock(sid, eng)
    return confluence(eng.gate, s.clock, s.pair, _tfs(timeframes), with_patterns)
