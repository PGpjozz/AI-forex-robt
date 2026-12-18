"""Live market: sync newest candles from OANDA and keep a live session's clock at 'now'."""
from __future__ import annotations

from dataclasses import asdict
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..live import oanda
from ..replay.engine import ReplayEngine
from .replay import get_engine

router = APIRouter(prefix="/live", tags=["live"])
LIVE_PREFIX = "LIVE · "


class LiveIn(BaseModel):
    pair: str


def _sync(eng: ReplayEngine, pair: str) -> dict:
    try:
        return oanda.sync(eng.gate.ingest_target(), [pair])
    except LookupError as e:
        raise HTTPException(400, str(e)) from e
    except PermissionError as e:
        raise HTTPException(401, str(e)) from e
    except Exception as e:  # network/API problems: report, don't crash
        raise HTTPException(502, f"OANDA request failed: {e}") from e


@router.get("/status")
def status():
    return {"configured": bool(oanda.token()), "environment": oanda.environment()}


@router.post("/sessions")
def live_session(body: LiveIn, eng: ReplayEngine = Depends(get_engine)):
    """Open (or reuse) the live session for a pair, after syncing its newest candles."""
    pair = body.pair.upper()
    sync = _sync(eng, pair)
    name = f"{LIVE_PREFIX}{pair}"
    existing = next((s for s in eng.repo.list_sessions() if s.name == name), None)
    now = oanda.market_now()
    if existing is None or existing.end <= now:
        s = eng.create_session(pair, now, now + timedelta(days=365), "H1", name=name)
    else:
        s = existing
        if now > s.clock:
            s, _ = eng.jump_to(s.id, now)
    return {"session": asdict(s), "sync": sync}


@router.post("/sessions/{sid}/refresh")
def refresh(sid: str, eng: ReplayEngine = Depends(get_engine)):
    try:
        s = eng.repo.get_session(sid)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    if not s.name.startswith(LIVE_PREFIX):
        raise HTTPException(400, "Not a live session")
    sync = _sync(eng, s.pair)
    now = min(oanda.market_now(), s.end)
    resolved = []
    if now > s.clock:
        s, resolved = eng.jump_to(s.id, now)
    out_resolved = []
    for p in resolved:
        d = asdict(p)
        d["direction"], d["confidence"] = p.direction, p.confidence
        out_resolved.append(d)
    return {"session": asdict(s), "resolved": out_resolved, "sync": sync}
