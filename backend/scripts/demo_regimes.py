"""Does a pattern's edge depend on the market regime? (offline, no database)

  python -m scripts.demo_regimes

Synthetic H1 data alternates between uptrend stretches and ranging stretches.
The same V-shaped pattern is planted in both, but it is followed by a rally in
trends and a drop in ranges. At every planted V in the test period we ask the
pattern search for p_up, with and without the regime filter, and compare it to
what actually happened.
"""
import numpy as np
import pandas as pd

from app.data.store import InMemoryCandleStore
from app.data.time_gate import TimeGate
from app.data.timeframes import Timeframe
from app.patterns.search import find_similar

WINDOW, HORIZON, SEG = 24, 12, 600


def regime_switching_h1(n=7200, seed=21):
    rng=np.random.default_rng(seed)
    level=np.zeros(n)
    i=1
    while i<n:
        trending=(i//SEG)%2==0
        if trending: level[i]=level[i-1]+rng.normal(1.5,2.0)
        else:
            mean=level[(i//SEG)*SEG-1]
            level[i]=mean+0.95*(level[i-1]-mean)+rng.normal(0,2.5)
        i+=1
    v=np.r_[np.linspace(0,-30,13)[1:],np.linspace(-30,0,13)[1:]]
    for s in range(150,n-60,110):
        a,b=(s//SEG)%2,((s+48)//SEG)%2
        if a!=b: continue
        trending=a==0
        after=np.linspace(0,50,13)[1:] if trending else np.linspace(0,-40,13)[1:]
        if trending:
            seg=np.r_[v, v[-1]+after]+rng.normal(0,0.3,36)
            shift=level[s-1]+seg[-1]-level[s+35]
            level[s:s+36]=level[s-1]+seg
            level[s+36:]+=shift
        else:   # drop, then drift back into the range (no lasting move)
            back=level[s+48]-level[s-1]
            seg=np.r_[v, after, np.linspace(-40, back, 13)[1:]]+rng.normal(0,0.3,48)
            level[s:s+48]=level[s-1]+seg
    c=1.1+level*1e-4; o=np.r_[c[0],c[:-1]]
    idx=pd.date_range("2022-01-03",periods=n,freq="1h",tz="UTC")
    return pd.DataFrame({"open_time":idx,"open":o,"high":np.maximum(o,c)+3e-5,"low":np.minimum(o,c)-3e-5,"close":c,"volume":1.0})


def plant_starts(n=7200):
    return [(st, (st // SEG) % 2 == 0) for st in range(150, n - 60, 110)
            if (st // SEG) % 2 == ((st + 48) // SEG) % 2]


def main() -> None:
    h1 = regime_switching_h1()
    store = InMemoryCandleStore()
    store.upsert("EURUSD", Timeframe.H1, h1)
    gate = TimeGate(store)

    rows = []
    for st, trending in plant_starts():
        if st < 4200:
            continue  # first ~6 months are history only
        as_of = h1.open_time.iloc[st + WINDOW].to_pydatetime()  # right after the V completes
        went_up = trending
        for filt in (False, True):
            r = find_similar(gate, as_of, "EURUSD", "H1", window=WINDOW, horizon=HORIZON,
                             k=20, regime_filter=filt)
            if r.suggested_p_up is None:
                continue
            rows.append({"stretch": "trend" if trending else "range", "filter": filt,
                         "regime": r.regime["trend"], "p_up": r.suggested_p_up,
                         "correct": (r.suggested_p_up >= 0.5) == went_up,
                         "brier": (r.suggested_p_up - went_up) ** 2})
    df = pd.DataFrame(rows)
    print(f"{df.shape[0] // 2} planted V's in the test period\n")
    for filt, label in ((False, "A) Search ALL history"), (True, "B) Search SAME regime only")):
        d = df[df["filter"] == filt]
        print(f"{label}:  right {d.correct.mean():.0%}   Brier {d.brier.mean():.3f} (0.25 = coin flip)")
        for stretch, g in d.groupby("stretch"):
            truth = "rally" if stretch == "trend" else "drop"
            print(f"    in {stretch} stretches (truth: {truth}): avg p_up {g.p_up.mean():.2f}, "
                  f"right {g.correct.mean():.0%}  (n={len(g)})")
    tags = df[df["filter"]].groupby(["stretch", "regime"]).size()
    print("\nHow the regime detector labelled each V (stretch -> label):")
    for (stretch, reg), n in tags.items():
        print(f"    {stretch:<6} -> {reg}: {n}")


if __name__ == "__main__":
    main()
