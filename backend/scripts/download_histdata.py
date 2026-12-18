"""Download free 1-minute forex history from HistData.com and store it for local mode.

  python -m scripts.download_histdata                       # defaults below
  python -m scripts.download_histdata --pairs EURUSD GBPUSD --from-year 2022

Past years come as one file per year; the current year comes month by month.
Raw zips are kept in data/raw so re-running skips what's already downloaded.
HistData prices are bid quotes; timestamps (fixed EST, UTC-5) are converted to UTC.
"""
from __future__ import annotations

import argparse
import io
import re
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import requests

from app import config
from app.data.loaders import load_histdata_m1
from app.data.local_files import import_m1, summary

DEFAULT_PAIRS = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF"]
PAGE = "https://www.histdata.com/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/{pair}/{period}"
GET = "https://www.histdata.com/get.php"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) forex-pattern-lab/1.0"


def find_token(html: str) -> str | None:
    m = re.search(r'id=["\']tk["\'][^>]*value=["\']([^"\']+)', html) or \
        re.search(r'value=["\']([^"\']+)["\'][^>]*id=["\']tk["\']', html)
    return m.group(1) if m else None


def fetch_zip(session: requests.Session, pair: str, year: int, month: int | None) -> bytes:
    period = f"{year}/{month}" if month else f"{year}"
    page_url = PAGE.format(pair=pair.lower(), period=period)
    page = session.get(page_url, timeout=60)
    page.raise_for_status()
    token = find_token(page.text)
    if not token:
        raise LookupError("no download token on page (period not available yet?)")
    data = {"tk": token, "date": str(year),
            "datemonth": f"{year}{month:02d}" if month else str(year),
            "platform": "ASCII", "timeframe": "M1", "fxpair": pair.upper()}
    r = session.post(GET, data=data, timeout=300,
                     headers={"Referer": page_url, "Origin": "https://www.histdata.com"})
    r.raise_for_status()
    if not r.content.startswith(b"PK"):
        raise LookupError("HistData did not return a zip file")
    return r.content


def read_zip(blob: bytes):
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".csv")]
        if not names:
            raise LookupError("zip contains no CSV")
        return load_histdata_m1(io.BytesIO(z.read(names[0])))


def periods(from_year: int, now: datetime):
    for y in range(from_year, now.year):
        yield y, None
    for m in range(1, now.month + 1):
        yield now.year, m


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--pairs", nargs="+", default=DEFAULT_PAIRS)
    p.add_argument("--from-year", type=int, default=datetime.now(timezone.utc).year - 4)
    p.add_argument("--data-dir", default=config.DATA_DIR)
    a = p.parse_args()

    data_dir = Path(a.data_dir)
    raw = data_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    session = requests.Session()
    session.headers["User-Agent"] = UA
    ok = failed = 0

    for pair in [x.upper() for x in a.pairs]:
        print(f"\n== {pair} ==", flush=True)
        for year, month in periods(a.from_year, now):
            label = f"{year}-{month:02d}" if month else str(year)
            zip_path = raw / f"{pair}_{label}.zip"
            # Re-download the current and previous month: they may have been incomplete.
            fresh = month is not None and (year, month) >= ((now.year, now.month - 1) if now.month > 1
                                                           else (now.year, 1))
            try:
                if zip_path.exists() and not fresh:
                    blob = zip_path.read_bytes()
                    src = "cached"
                else:
                    blob = fetch_zip(session, pair, year, month)
                    zip_path.write_bytes(blob)
                    src = f"{len(blob) / 1e6:.1f} MB"
                    time.sleep(1.0)  # be polite to a free service
                m1 = read_zip(blob)
                counts = import_m1(data_dir, pair, m1)
                print(f"  {label}: {len(m1):>8,} one-minute bars ({src}) -> H1 total {counts['H1']:,}", flush=True)
                ok += 1
            except Exception as e:  # keep going: one missing month shouldn't stop the rest
                print(f"  {label}: skipped ({e})", flush=True)
                failed += 1

    print("\nStored data:")
    for row in summary(data_dir):
        print(f"  {row['pair']}: {row['h1_bars']:,} hourly bars, {row['first']:%Y-%m-%d} -> {row['last']:%Y-%m-%d}")
    print(f"\nDone: {ok} periods loaded, {failed} skipped. Data folder: {data_dir.resolve()}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
