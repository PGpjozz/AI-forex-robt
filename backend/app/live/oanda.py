"""Live candles from OANDA's v20 REST API (free practice account works).

Settings (environment variables, set in Vercel - never in code):
  OANDA_API_TOKEN   personal access token from OANDA "Manage API Access"
  OANDA_ENV         "practice" (default) or "live"

Only COMPLETE candles are stored, as bid prices (same basis as HistData), so the
time gate's rules are unchanged: nothing still forming ever reaches the app.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone

import pandas as pd

from ..data.store import COLUMNS
from ..data.timeframes import Timeframe

HOSTS = {"practice": "https://api-fxpractice.oanda.com", "live": "https://api-fxtrade.oanda.com"}
GRANULARITY = {Timeframe.M1: "M1", Timeframe.M5: "M5", Timeframe.M15: "M15", Timeframe.M30: "M30",
               Timeframe.H1: "H1", Timeframe.H4: "H4", Timeframe.D1: "D"}
MAX_COUNT = 5000
LIVE_TIMEFRAMES = (Timeframe.M15, Timeframe.H1)


def token() -> str:
    return os.getenv("OANDA_API_TOKEN", "").strip()


def environment() -> str:
    env = os.getenv("OANDA_ENV", "practice").strip().lower()
    return env if env in HOSTS else "practice"


def instrument(pair: str) -> str:
    pair = pair.upper()
    return f"{pair[:3]}_{pair[3:]}"


def parse_candles(payload: dict) -> pd.DataFrame:
    rows = []
    for c in payload.get("candles", []):
        if not c.get("complete"):
            continue
        px = c.get("bid") or c.get("mid")
        rows.append((pd.Timestamp(c["time"]).tz_convert("UTC") if pd.Timestamp(c["time"]).tzinfo
                     else pd.Timestamp(c["time"], tz="UTC"),
                     float(px["o"]), float(px["h"]), float(px["l"]), float(px["c"]), float(c.get("volume", 0))))
    df = pd.DataFrame(rows, columns=COLUMNS)
    if not df.empty:
        df["open_time"] = pd.to_datetime(df["open_time"], utc=True)
    return df


def fetch(pair: str, tf: Timeframe, start: datetime | None, http=None) -> pd.DataFrame:
    """Complete candles from `start` (inclusive) up to now; the newest 5000 if start is None."""
    import requests

    http = http or requests.Session()
    url = f"{HOSTS[environment()]}/v3/instruments/{instrument(pair)}/candles"
    headers = {"Authorization": f"Bearer {token()}", "Accept-Datetime-Format": "RFC3339"}
    frames = []
    cursor = start
    for _ in range(50):  # safety cap: 50 x 5000 candles
        params = {"granularity": GRANULARITY[tf], "price": "B", "count": MAX_COUNT}
        if cursor is not None:
            params["from"] = pd.Timestamp(cursor).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%S.000000000Z")
        r = http.get(url, headers=headers, params=params, timeout=30)
        if r.status_code == 401:
            raise PermissionError("OANDA rejected the API token (check OANDA_API_TOKEN / OANDA_ENV)")
        r.raise_for_status()
        payload = r.json()
        df = parse_candles(payload)
        frames.append(df)
        raw = payload.get("candles", [])
        if cursor is None or len(raw) < MAX_COUNT or df.empty:
            break
        cursor = df["open_time"].iloc[-1] + tf.delta
    out = pd.concat(frames) if frames else parse_candles({})
    return out.drop_duplicates("open_time").sort_values("open_time").reset_index(drop=True)


_last_sync: dict[str, float] = {}


def sync(store, pairs: list[str], min_interval: float = 20.0, http=None,
         now: datetime | None = None) -> dict:
    """Bring stored M15/H1 candles up to date for `pairs`. Throttled per pair."""
    if not token():
        raise LookupError("Live data is not set up: add OANDA_API_TOKEN in the hosting settings")
    result = {}
    for pair in [p.upper() for p in pairs]:
        if time.monotonic() - _last_sync.get(pair, -1e9) < min_interval:
            result[pair] = {"skipped": "synced moments ago"}
            continue
        info = {}
        for tf in LIVE_TIMEFRAMES:
            last = store.last_open_time(pair, tf)
            start = (last + tf.delta) if last is not None else None
            df = fetch(pair, tf, start, http=http)
            if not df.empty:
                store.upsert(pair, tf, df)
            info[tf.value] = {"new": len(df), "latest": (df["open_time"].iloc[-1] if not df.empty else last)}
        _last_sync[pair] = time.monotonic()
        result[pair] = info
    return result


def market_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)

