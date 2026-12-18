"""FastAPI entry point. Every endpoint reads candles via the time gate only."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Query

from . import config
from .api import analysis as analysis_api
from .api import insights as insights_api
from .api import patterns as patterns_api
from .api import replay as replay_api
from .data import time_gate
from .data.store import PostgresCandleStore
from .data.timeframes import Timeframe
from .replay.engine import ReplayEngine
from .replay.repository import PostgresJournalRepo

def _demo_setup() -> None:
    """FOREX_DEMO=1: synthetic correlated data in memory, no database needed."""
    from .data.loaders import synthetic_market
    from .data.store import InMemoryCandleStore
    from .replay.repository import InMemoryJournalRepo

    store = InMemoryCandleStore()
    market = synthetic_market()
    for pair, df in market.items():
        store.upsert(pair, Timeframe.M1, df)
    time_gate.configure(store)
    # Also store H1 built from the same M1 data, so H1/H4/D1 requests are fast.
    from datetime import timedelta
    for pair, df in market.items():
        end = df["open_time"].iloc[-1].to_pydatetime() + timedelta(minutes=1)
        h1 = time_gate.get_data_as_of(end, pair, Timeframe.H1, lookback=100_000)
        store.upsert(pair, Timeframe.H1, h1.drop(columns="close_time"))
    replay_api.set_engine(ReplayEngine(time_gate.current_gate(), InMemoryJournalRepo()))


def _local_setup() -> None:
    """FOREX_MODE=local: real price files from scripts/download_histdata.py + SQLite journal."""
    import os

    from .data.local_files import load_store
    from .replay.repository import SqliteJournalRepo

    store = load_store(config.DATA_DIR)
    if not store.pairs():
        raise RuntimeError(f"No price data in {config.DATA_DIR}. Run load-real-data.bat first "
                           "(or python -m scripts.download_histdata).")
    time_gate.configure(store)
    replay_api.set_engine(ReplayEngine(time_gate.current_gate(),
                                       SqliteJournalRepo(os.path.join(config.DATA_DIR, "journal.sqlite"))))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if config.MODE == "demo":
        _demo_setup()
    elif config.MODE == "local":
        _local_setup()
    else:
        time_gate.configure(PostgresCandleStore(config.DATABASE_URL))
        replay_api.set_engine(ReplayEngine(time_gate.current_gate(),
                                           PostgresJournalRepo(config.DATABASE_URL)))
    yield


app = FastAPI(title="Forex Pattern Analysis", lifespan=lifespan)
app.include_router(replay_api.router)
app.include_router(patterns_api.router)
app.include_router(analysis_api.router)
app.include_router(insights_api.router)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "demo": config.MODE == "demo", "mode": config.MODE}


@app.get("/pairs")
def pairs() -> list[dict]:
    """Available pairs and their date ranges (for the session form)."""
    return time_gate.current_gate().catalog()


@app.get("/candles")
def candles(
    pair: str = Query(..., examples=["EURUSD"]),
    timeframe: Timeframe = Timeframe.H1,
    as_of: datetime | None = Query(None, description="UTC; defaults to now"),
    lookback: int = Query(500, ge=1, le=5000),
):
    as_of = as_of or datetime.now(timezone.utc)
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    try:
        df = time_gate.get_data_as_of(as_of, pair.upper(), timeframe, lookback)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {
        "pair": pair.upper(),
        "timeframe": timeframe.value,
        "as_of": as_of.isoformat(),
        "candles": [
            {"time": int(r.open_time.timestamp()), "open": r.open, "high": r.high,
             "low": r.low, "close": r.close, "volume": r.volume}
            for r in df.itertuples(index=False)
        ],
    }
