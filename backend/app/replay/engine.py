"""Replay "time machine" and prediction journal.

All market data is read through the time gate at the session's clock, so
whatever you (or a model) see in replay is exactly what was knowable then.
Rules enforced here:
  * the clock only moves forward, and never past the session end;
  * a prediction is stamped with the current clock — it cannot be backdated;
  * a prediction's horizon is N real trading bars after entry (weekends and
    gaps skipped); it is graded only once those N bars have closed by the
    clock, using data as of the Nth bar's close.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from ..analysis.regime import regime_at, regime_tags
from ..data.time_gate import TimeGate
from ..data.timeframes import Timeframe
from ..markets import pip_size
from .models import Outcome, Prediction, ReplaySession, Status
from .repository import JournalRepo


class ReplayEngine:
    def __init__(self, gate: TimeGate, repo: JournalRepo) -> None:
        self.gate = gate
        self.repo = repo

    # ---- sessions -------------------------------------------------------------
    def create_session(self, pair: str, start: datetime, end: datetime,
                       step_timeframe: Timeframe | str = Timeframe.H1, name: str = "") -> ReplaySession:
        tf = Timeframe(step_timeframe)
        start, end = _utc(start), _utc(end)
        if end <= start:
            raise ValueError("end must be after start")
        s = ReplaySession(pair=pair.upper(), start=start, end=end, clock=start,
                          step_timeframe=tf, name=name)
        self.repo.save_session(s)
        return s

    def view(self, session_id: str, timeframe: Timeframe | str, lookback: int = 300) -> pd.DataFrame:
        s = self.repo.get_session(session_id)
        return self.gate.get_data_as_of(s.clock, s.pair, timeframe, lookback)

    def step(self, session_id: str, bars: int = 1) -> tuple[ReplaySession, list[Prediction]]:
        if bars < 1:
            raise ValueError("bars must be >= 1 (the clock never moves backwards)")
        s = self.repo.get_session(session_id)
        return self._move_clock(s, s.clock + s.step_timeframe.delta * bars)

    def jump_to(self, session_id: str, when: datetime) -> tuple[ReplaySession, list[Prediction]]:
        s = self.repo.get_session(session_id)
        when = _utc(when)
        if when <= s.clock:
            raise ValueError("Can only jump forward in time")
        return self._move_clock(s, when)

    def _move_clock(self, s: ReplaySession, target: datetime):
        s.clock = min(target, s.end)
        self.repo.save_session(s)
        return s, self.resolve_due(s.id)

    # ---- predictions ----------------------------------------------------------
    def predict(self, session_id: str, timeframe: Timeframe | str, horizon_bars: int,
                p_up: float, target: float | None = None, stop: float | None = None,
                rationale: str = "", tags: list[str] | None = None) -> Prediction:
        s = self.repo.get_session(session_id)
        tf = Timeframe(timeframe)
        if horizon_bars < 1:
            raise ValueError("horizon_bars must be >= 1")
        if not 0.01 <= p_up <= 0.99:
            raise ValueError("p_up must be between 0.01 and 0.99 — nothing is certain")

        last = self.gate.get_data_as_of(s.clock, s.pair, tf, lookback=1)
        if last.empty:
            raise LookupError("No closed candles yet at this point in the replay")
        entry_time = last["close_time"].iloc[-1].to_pydatetime()
        entry_price = float(last["close"].iloc[-1])
        stale = s.clock - entry_time
        if stale > max(2 * tf.delta, timedelta(hours=3)):
            raise ValueError(f"Market looks closed: the last {tf.value} candle closed "
                             f"{stale.total_seconds() / 3600:.0f}h before the replay clock. "
                             "Step forward to when it reopens.")
        earliest_end = entry_time + tf.delta * horizon_bars
        if earliest_end > s.end:
            raise ValueError(f"Horizon can't finish before {earliest_end:%Y-%m-%d %H:%M}, "
                             "after the session end")

        _check_levels(p_up, entry_price, target, stop)
        # Auto-tag with the regime at the moment of the call so scores can be
        # broken down by "trending vs ranging", "high vs low vol", session.
        auto = regime_tags(regime_at(self.gate, s.clock, s.pair, tf))
        tags = list(dict.fromkeys([*(tags or []), *auto]))
        p = Prediction(session_id=s.id, pair=s.pair, timeframe=tf, made_at=s.clock,
                       entry_time=entry_time, entry_price=entry_price,
                       horizon_bars=horizon_bars, p_up=p_up, target=target, stop=stop,
                       rationale=rationale, tags=tags)
        self.repo.save_prediction(p)
        return p

    def resolve_due(self, session_id: str) -> list[Prediction]:
        s = self.repo.get_session(session_id)
        done = []
        for p in self.repo.list_predictions(session_id):
            if p.status is not Status.OPEN:
                continue
            resolve_at = self._horizon_close(p, s.clock)
            if resolve_at is not None:
                p.resolve_at = resolve_at
                self._grade(p)
            elif s.clock >= s.end:
                p.status = Status.VOID
            else:
                continue
            self.repo.save_prediction(p)
            done.append(p)
        return done

    def _horizon_close(self, p: Prediction, clock: datetime) -> datetime | None:
        """Close time of the Nth bar after entry, if it has closed by `clock`."""
        if clock < p.entry_time + p.timeframe.delta * p.horizon_bars:
            return None  # can't possibly have N bars yet
        n = int((clock - p.entry_time) / p.timeframe.delta) + 2
        bars = self.gate.get_data_as_of(clock, p.pair, p.timeframe, lookback=n)
        after = bars[bars["open_time"] >= pd.Timestamp(p.entry_time)]
        if len(after) < p.horizon_bars:
            return None
        return after["close_time"].iloc[p.horizon_bars - 1].to_pydatetime()

    def _grade(self, p: Prediction) -> None:
        path = self._price_path(p)
        if path.empty:
            p.status = Status.VOID
            return

        up = p.p_up >= 0.5
        if p.target is not None or p.stop is not None:
            for bar in path.itertuples(index=False):
                hit_t = p.target is not None and (bar.high >= p.target if up else bar.low <= p.target)
                hit_s = p.stop is not None and (bar.low <= p.stop if up else bar.high >= p.stop)
                if hit_s or hit_t:  # both in one bar -> assume the worse case (stop)
                    p.outcome = Outcome.STOP if hit_s else Outcome.TARGET
                    p.exit_price = p.stop if hit_s else p.target
                    p.exit_time = bar.close_time.to_pydatetime()
                    break
        if p.outcome is None:
            last = path.iloc[-1]
            p.outcome = Outcome.HORIZON
            p.exit_price = float(last["close"])
            p.exit_time = last["close_time"].to_pydatetime()

        p.went_up = p.exit_price > p.entry_price
        sign = 1 if up else -1
        p.return_pips = round(sign * (p.exit_price - p.entry_price) / pip_size(p.pair), 1)
        p.status = Status.RESOLVED

    def _price_path(self, p: Prediction) -> pd.DataFrame:
        """Finest available bars between entry and horizon, read as of the horizon."""
        # finest timeframe the store can provide (M1 locally, M15 online, ...)
        for tf in (Timeframe.M1, Timeframe.M5, Timeframe.M15, Timeframe.M30, p.timeframe):
            if not tf.divides(p.timeframe):
                continue
            n = int((p.resolve_at - p.entry_time) / tf.delta) + 5
            try:
                bars = self.gate.get_data_as_of(p.resolve_at, p.pair, tf, lookback=n)
            except LookupError:
                continue
            return bars[bars["open_time"] >= pd.Timestamp(p.entry_time)].reset_index(drop=True)
        return pd.DataFrame()


def _check_levels(p_up, entry, target, stop) -> None:
    if target is None and stop is None:
        return
    up = p_up >= 0.5
    if target is not None and (target <= entry if up else target >= entry):
        raise ValueError(f"Target must be {'above' if up else 'below'} entry {entry:.5f} "
                         f"for an {'up' if up else 'down'} call")
    if stop is not None and (stop >= entry if up else stop <= entry):
        raise ValueError(f"Stop must be {'below' if up else 'above'} entry {entry:.5f}")


def _utc(ts: datetime) -> datetime:
    if ts.tzinfo is None:
        raise ValueError("Timestamps must be timezone-aware (UTC)")
    return pd.Timestamp(ts).tz_convert("UTC").to_pydatetime()

