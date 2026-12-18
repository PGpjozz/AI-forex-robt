"""Let the pattern search make the calls in a replay, then score it (offline, no database).

  python -m scripts.demo_patterns

Two runs:
  1. random-walk data  -> should show NO skill (proves the system isn't fooling itself)
  2. data with a planted repeating pattern -> should show clear skill
"""
from datetime import timedelta

import numpy as np
import pandas as pd

from app.data.loaders import synthetic_m1
from app.data.store import InMemoryCandleStore
from app.data.time_gate import TimeGate
from app.data.timeframes import Timeframe
from app.patterns.search import find_similar
from app.replay.engine import ReplayEngine
from app.replay.repository import InMemoryJournalRepo
from app.replay.scoring import score

WINDOW, HORIZON = 24, 12


def planted_h1(n=5000, seed=3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    v = np.concatenate([np.linspace(0, -40, 13)[1:], np.linspace(-40, 0, 13)[1:]])
    rally = np.linspace(0, 60, 13)[1:]
    steps = rng.normal(0, 2.0, n)
    for s in range(150, n - 100, 90):
        steps[s:s + 24] = np.diff(np.r_[0, v]) + rng.normal(0, 0.3, 24)
        steps[s + 24:s + 36] = np.diff(np.r_[0, rally]) + rng.normal(0, 0.3, 12)
    c = 1.1 + np.cumsum(steps) * 1e-4
    o = np.r_[c[0], c[:-1]]
    idx = pd.date_range("2023-01-02", periods=n, freq="1h", tz="UTC")
    return pd.DataFrame({"open_time": idx, "open": o, "high": np.maximum(o, c) + 2e-5,
                         "low": np.minimum(o, c) - 2e-5, "close": c, "volume": 1.0})


def run(label: str, store: InMemoryCandleStore, start, end) -> None:
    eng = ReplayEngine(TimeGate(store), InMemoryJournalRepo())
    s = eng.create_session("EURUSD", start, end, "H1", name=label)
    while s.clock < s.end:
        r = find_similar(eng.gate, s.clock, "EURUSD", "H1", window=WINDOW, horizon=HORIZON, k=25)
        if r.suggested_p_up is not None and len(r.matches) >= 20 and \
                abs(r.suggested_p_up - 0.5) >= 0.05:          # only call when there's a lean
            try:
                eng.predict(s.id, "H1", HORIZON, r.suggested_p_up, rationale="DTW pattern search",
                            tags=["dtw"])
            except ValueError:
                pass
        s, _ = eng.step(s.id, 6)
    sc = score(eng.repo.list_predictions(s.id))
    keys = ["resolved", "hit_rate", "brier", "brier_skill", "total_pips", "avg_pips"]
    print(f"\n{label}\n  " + "  ".join(f"{k}={sc.get(k)}" for k in keys))
    for row in sc.get("calibration", []):
        print(f"    {row['bucket']:>8}: {row['count']:3d} calls, said {row['avg_confidence']:.0%}, "
              f"right {row['hit_rate']:.0%}")


def main() -> None:
    rw = InMemoryCandleStore()
    m1 = synthetic_m1("2024-01-01", days=150)
    rw.upsert("EURUSD", Timeframe.M1, m1)
    t0 = m1.open_time.iloc[0].to_pydatetime()
    run("1) Random walk (expect no skill)", rw, t0 + timedelta(days=90), t0 + timedelta(days=150))

    pl = InMemoryCandleStore()
    h1 = planted_h1()
    pl.upsert("EURUSD", Timeframe.H1, h1)
    t0 = h1.open_time.iloc[0].to_pydatetime()
    run("2) Planted pattern (expect skill)", pl, t0 + timedelta(hours=2500), t0 + timedelta(hours=4990))


if __name__ == "__main__":
    main()
