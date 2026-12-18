"""Pattern similarity search endpoints."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from ..data import time_gate
from ..data.timeframes import Timeframe
from ..patterns.search import find_similar
from ..replay.engine import ReplayEngine
from .replay import get_engine

router = APIRouter(tags=["patterns"])


def _params(window: int = Query(48, ge=5, le=500), horizon: int = Query(12, ge=1, le=500),
            k: int = Query(30, ge=1, le=200), band_frac: float = Query(0.1, ge=0, le=0.5),
            history_bars: int = Query(20_000, ge=500, le=200_000),
            regime_filter: bool = Query(False, description="Only compare against history in the same trend + volatility regime")) -> dict:
    return dict(window=window, horizon=horizon, k=k, band_frac=band_frac,
                history_bars=history_bars, regime_filter=regime_filter)


def _run(gate, as_of, pair, timeframe, params):
    try:
        return find_similar(gate, as_of, pair.upper(), timeframe, **params).to_dict()
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/patterns/search")
def search(pair: str, timeframe: Timeframe = Timeframe.H1,
           as_of: datetime | None = Query(None, description="UTC; defaults to now"),
           params: dict = Depends(_params)):
    as_of = as_of or datetime.now(timezone.utc)
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    return _run(time_gate.current_gate(), as_of, pair, timeframe, params)


@router.get("/replay/sessions/{sid}/patterns")
def replay_search(sid: str, timeframe: Timeframe = Timeframe.H1,
                  params: dict = Depends(_params), eng: ReplayEngine = Depends(get_engine)):
    """Pattern search at the replay clock — only history knowable at that moment."""
    try:
        s = eng.repo.get_session(sid)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    return _run(eng.gate, s.clock, s.pair, timeframe, params)
