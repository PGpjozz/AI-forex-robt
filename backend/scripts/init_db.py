"""Create the database tables (safe to re-run).

Works on TimescaleDB (hypertable + compression) and on plain PostgreSQL such as
Neon, where TimescaleDB-only statements are skipped with a note.
"""
from __future__ import annotations

import sys
from pathlib import Path

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
TIMESCALE_WORDS = ("timescaledb", "hypertable", "compress")


def apply_schema(dsn: str, verbose: bool = True) -> None:
    import psycopg

    with psycopg.connect(dsn, autocommit=True, prepare_threshold=None) as c:
        for f in sorted(SQL_DIR.glob("*.sql")):
            for stmt in f.read_text().split(";"):
                s = "\n".join(l for l in stmt.splitlines() if not l.strip().startswith("--")).strip()
                if not s:
                    continue
                try:
                    c.execute(s)
                except psycopg.Error as e:
                    if any(w in s.lower() for w in TIMESCALE_WORDS):
                        if verbose:
                            print(f"  (skipped TimescaleDB-only step: {str(e).splitlines()[0][:80]})")
                        continue
                    raise


if __name__ == "__main__":
    from app import config

    apply_schema(sys.argv[1] if len(sys.argv) > 1 else config.DATABASE_URL)
    print("Schema ready.")
