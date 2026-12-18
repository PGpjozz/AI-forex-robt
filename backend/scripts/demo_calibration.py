"""Calibration loop (offline, no database):

  python -m scripts.demo_calibration

1. The pattern search makes calls through a replay on synthetic data that has
   a real (planted) edge.
2. The calibration report checks whether its probabilities were honest.
3. A correction learned ONLY from the first half is applied to the second half
   to see whether it improves calls it has never seen.
"""
from datetime import timedelta

import numpy as np

from app.data.store import InMemoryCandleStore
from app.data.time_gate import TimeGate
from app.data.timeframes import Timeframe
from app.patterns.search import find_similar
from app.replay.calibration import calibration_report, fit_platt
from app.replay.engine import ReplayEngine
from app.replay.repository import InMemoryJournalRepo
from scripts.demo_patterns import planted_h1


def main() -> None:
    h1 = planted_h1()
    store = InMemoryCandleStore()
    store.upsert("EURUSD", Timeframe.H1, h1)
    eng = ReplayEngine(TimeGate(store), InMemoryJournalRepo())
    t0 = h1.open_time.iloc[0].to_pydatetime()
    s = eng.create_session("EURUSD", t0 + timedelta(hours=1500), t0 + timedelta(hours=4990), "H1")
    while s.clock < s.end:
        r = find_similar(eng.gate, s.clock, "EURUSD", "H1", window=24, horizon=12, k=25)
        if r.suggested_p_up is not None and len(r.matches) >= 20:
            try:
                eng.predict(s.id, "H1", 12, r.suggested_p_up, tags=["dtw"])
            except ValueError:
                pass
        s, _ = eng.step(s.id, 6)

    preds = eng.repo.list_predictions(s.id)
    rep = calibration_report(preds)
    print(f"{rep['count']} graded calls  |  Brier {rep['brier']}  ECE {rep['ece']}  "
          f"overconfidence {rep['overconfidence']:+.3f}\n  {rep['verdict']}\n")
    print("  said p_up   actually up   (calls)")
    for b in rep["reliability_curve"]:
        print(f"    {b['avg_p_up']:.2f}         {b['actual_up']:.2f}       ({b['count']})")

    graded = sorted([p for p in preds if p.went_up is not None], key=lambda p: p.resolve_at)
    half = len(graded) // 2
    f = np.array([p.p_up for p in graded]); y = np.array([float(p.went_up) for p in graded])
    m = fit_platt(f[:half], y[:half])
    raw = ((f[half:] - y[half:]) ** 2).mean()
    cal = ((np.array([m(x) for x in f[half:]]) - y[half:]) ** 2).mean()
    print(f"\nCorrection learned from the first {half} calls: a={m.a:.2f}, b={m.b:+.2f}")
    print(f"Second half Brier: raw {raw:.4f}  ->  corrected {cal:.4f}  "
          f"({'better' if cal < raw else 'worse'})")


if __name__ == "__main__":
    main()
