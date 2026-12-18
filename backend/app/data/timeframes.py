"""Timeframe definitions shared across the app."""
from __future__ import annotations

from datetime import timedelta
from enum import Enum


class Timeframe(str, Enum):
    M1 = "M1"
    M5 = "M5"
    M15 = "M15"
    M30 = "M30"
    H1 = "H1"
    H4 = "H4"
    D1 = "D1"

    @property
    def delta(self) -> timedelta:
        return _DELTAS[self]

    @property
    def pandas_freq(self) -> str:
        return _PANDAS_FREQ[self]

    def divides(self, other: "Timeframe") -> bool:
        """True if bars of `other` can be built exactly from bars of self."""
        return other.delta % self.delta == timedelta(0) and other.delta >= self.delta


_DELTAS = {
    Timeframe.M1: timedelta(minutes=1),
    Timeframe.M5: timedelta(minutes=5),
    Timeframe.M15: timedelta(minutes=15),
    Timeframe.M30: timedelta(minutes=30),
    Timeframe.H1: timedelta(hours=1),
    Timeframe.H4: timedelta(hours=4),
    Timeframe.D1: timedelta(days=1),
}

_PANDAS_FREQ = {
    Timeframe.M1: "1min",
    Timeframe.M5: "5min",
    Timeframe.M15: "15min",
    Timeframe.M30: "30min",
    Timeframe.H1: "1h",
    Timeframe.H4: "4h",
    Timeframe.D1: "1D",
}
