"""Run a full replay offline (no database) with a toy momentum rule, then print the score.

  python -m scripts.demo_replay

The data is a random walk, so a Brier skill near 0 is the CORRECT result —
it shows the scoring can't be fooled into finding an edge that isn't there.
"""
import json
from datetime import datetime, timezone

from app.data.loaders import synthetic_m1
from app.data.store import InMemoryCandleStore
from app.data.time_gate import TimeGate
from app.data.timeframes import Timeframe
from app.replay.engine import ReplayEngine
from app.replay.repository import InMemoryJournalRepo
from app.replay.scoring import score

UTC = timezone.utc


def main() -> None:
    store = InMemoryCandleStore()
    store.upsert("EURUSD", Timeframe.M1, synthetic_m1("2024-01-01", days=60))
    eng = ReplayEngine(TimeGate(store), InMemoryJournalRepo())
    s = eng.create_session("EURUSD", datetime(2024, 1, 8, tzinfo=UTC),
                           datetime(2024, 2, 26, tzinfo=UTC), "H4", name="momentum demo")

    while True:
        bars = eng.view(s.id, "H4", lookback=6)
        if len(bars) == 6:
            move = bars.close.iloc[-1] - bars.close.iloc[0]
            p_up = 0.6 if move > 0 else 0.4
            try:
                eng.predict(s.id, "H4", 3, p_up, rationale="6-bar momentum",
                            tags=["momentum", "trend_up" if move > 0 else "trend_down"])
            except ValueError:
                pass  # horizon would run past the session end
        s, _ = eng.step(s.id, 3)
        if s.clock >= s.end:
            break

    print(json.dumps(score(eng.repo.list_predictions(s.id)), indent=2, default=str))


if __name__ == "__main__":
    main()
