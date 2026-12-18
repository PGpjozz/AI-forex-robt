"""Data objects for replay sessions and the prediction journal."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from ..data.timeframes import Timeframe


class Status(str, Enum):
    OPEN = "open"          # waiting for its horizon to pass
    RESOLVED = "resolved"
    VOID = "void"          # session ended before N bars closed after entry


class Outcome(str, Enum):
    TARGET = "target"      # take-profit level touched first
    STOP = "stop"          # stop level touched first (also used when both hit in one bar)
    HORIZON = "horizon"    # neither level touched; graded on the close at the horizon


def new_id() -> str:
    return uuid.uuid4().hex[:12]


@dataclass
class ReplaySession:
    pair: str
    start: datetime
    end: datetime
    clock: datetime
    step_timeframe: Timeframe = Timeframe.H1
    name: str = ""
    id: str = field(default_factory=new_id)


@dataclass
class Prediction:
    session_id: str
    pair: str
    timeframe: Timeframe
    made_at: datetime          # replay clock when the prediction was made — never user-supplied
    entry_time: datetime       # close time of the last closed bar seen
    entry_price: float
    horizon_bars: int          # counted in real trading bars (weekends skipped)
    p_up: float                # probability price is higher at the horizon
    target: float | None = None
    stop: float | None = None
    rationale: str = ""
    tags: list[str] = field(default_factory=list)
    id: str = field(default_factory=new_id)
    resolve_at: datetime | None = None  # close of the Nth bar after entry; set when graded
    status: Status = Status.OPEN
    outcome: Outcome | None = None
    exit_price: float | None = None
    exit_time: datetime | None = None
    went_up: bool | None = None
    return_pips: float | None = None

    @property
    def direction(self) -> str:
        return "up" if self.p_up >= 0.5 else "down"

    @property
    def confidence(self) -> float:
        return max(self.p_up, 1 - self.p_up)
