"""Persistence for replay sessions and predictions (schema: sql/002_replay_journal.sql)."""
from __future__ import annotations

import json
from dataclasses import asdict, fields
from typing import Protocol

from ..data.timeframes import Timeframe
from .models import Outcome, Prediction, ReplaySession, Status


class JournalRepo(Protocol):
    def save_session(self, s: ReplaySession) -> None: ...
    def get_session(self, session_id: str) -> ReplaySession: ...
    def list_sessions(self) -> list[ReplaySession]: ...
    def save_prediction(self, p: Prediction) -> None: ...
    def list_predictions(self, session_id: str | None = None) -> list[Prediction]: ...


class InMemoryJournalRepo:
    """Thread-safe (the autopilot writes from a background thread while the API reads)."""

    def __init__(self) -> None:
        import threading

        self._sessions: dict[str, ReplaySession] = {}
        self._predictions: dict[str, Prediction] = {}
        self._lock = threading.RLock()

    def save_session(self, s):
        with self._lock:
            self._sessions[s.id] = s

    def get_session(self, session_id):
        with self._lock:
            try:
                return self._sessions[session_id]
            except KeyError:
                raise LookupError(f"No replay session {session_id}") from None

    def list_sessions(self):
        with self._lock:
            return list(self._sessions.values())

    def save_prediction(self, p):
        with self._lock:
            self._predictions[p.id] = p

    def list_predictions(self, session_id=None):
        with self._lock:
            ps = [p for p in self._predictions.values()
                  if session_id is None or p.session_id == session_id]
        return sorted(ps, key=lambda p: p.made_at)


_PRED_COLS = [f.name for f in fields(Prediction)]


class PostgresJournalRepo:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def _connect(self):
        from contextlib import contextmanager

        from psycopg.rows import dict_row, tuple_row

        from ..db import pool

        @contextmanager
        def conn():
            with pool(self._dsn).connection() as c:
                c.row_factory = dict_row
                try:
                    yield c
                finally:
                    c.row_factory = tuple_row  # pooled connection goes back as it came
        return conn()

    # sessions
    def save_session(self, s):
        with self._connect() as c:
            c.execute(
                """INSERT INTO replay_sessions (id, pair, start_time, end_time, clock, step_timeframe, name)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (id) DO UPDATE SET clock = EXCLUDED.clock, name = EXCLUDED.name""",
                (s.id, s.pair, s.start, s.end, s.clock, s.step_timeframe.value, s.name),
            )

    def get_session(self, session_id):
        with self._connect() as c:
            r = c.execute("SELECT * FROM replay_sessions WHERE id = %s", (session_id,)).fetchone()
        if r is None:
            raise LookupError(f"No replay session {session_id}")
        return self._session(r)

    def list_sessions(self):
        with self._connect() as c:
            rows = c.execute("SELECT * FROM replay_sessions ORDER BY created_at DESC").fetchall()
        return [self._session(r) for r in rows]

    @staticmethod
    def _session(r) -> ReplaySession:
        return ReplaySession(id=r["id"], pair=r["pair"], start=r["start_time"], end=r["end_time"],
                             clock=r["clock"], step_timeframe=Timeframe(r["step_timeframe"]),
                             name=r["name"])

    # predictions
    def save_prediction(self, p):
        row = asdict(p)
        row["timeframe"] = p.timeframe.value
        row["status"] = p.status.value
        row["outcome"] = p.outcome.value if p.outcome else None
        row["tags"] = json.dumps(p.tags)
        cols = ", ".join(_PRED_COLS)
        vals = ", ".join(f"%({k})s" for k in _PRED_COLS)
        updates = ", ".join(f"{k} = EXCLUDED.{k}" for k in _PRED_COLS if k != "id")
        with self._connect() as c:
            c.execute(f"INSERT INTO predictions ({cols}) VALUES ({vals}) "
                      f"ON CONFLICT (id) DO UPDATE SET {updates}", row)

    def list_predictions(self, session_id=None):
        sql = "SELECT * FROM predictions"
        args: tuple = ()
        if session_id:
            sql += " WHERE session_id = %s"
            args = (session_id,)
        with self._connect() as c:
            rows = c.execute(sql + " ORDER BY made_at", args).fetchall()
        out = []
        for r in rows:
            d = {k: r[k] for k in _PRED_COLS}
            d["timeframe"] = Timeframe(d["timeframe"])
            d["status"] = Status(d["status"])
            d["outcome"] = Outcome(d["outcome"]) if d["outcome"] else None
            d["tags"] = d["tags"] if isinstance(d["tags"], list) else json.loads(d["tags"] or "[]")
            out.append(Prediction(**d))
        return out


class SqliteJournalRepo:
    """Journal in a single local file (default data/journal.sqlite). No server needed."""

    def __init__(self, path: str) -> None:
        import sqlite3
        from pathlib import Path

        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._sqlite3, self._path = sqlite3, path
        with self._connect() as c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS replay_sessions (
                    id TEXT PRIMARY KEY, pair TEXT NOT NULL, start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL, clock TEXT NOT NULL, step_timeframe TEXT NOT NULL,
                    name TEXT NOT NULL DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS predictions (id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
                    made_at TEXT NOT NULL, body TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS predictions_session ON predictions(session_id, made_at);
                """)

    def _connect(self):
        con = self._sqlite3.connect(self._path)
        con.row_factory = self._sqlite3.Row
        return con

    def save_session(self, s):
        with self._connect() as c:
            c.execute(
                """INSERT INTO replay_sessions (id, pair, start_time, end_time, clock, step_timeframe, name)
                   VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET clock = excluded.clock, name = excluded.name""",
                (s.id, s.pair, s.start.isoformat(), s.end.isoformat(), s.clock.isoformat(),
                 s.step_timeframe.value, s.name))

    def get_session(self, session_id):
        with self._connect() as c:
            r = c.execute("SELECT * FROM replay_sessions WHERE id = ?", (session_id,)).fetchone()
        if r is None:
            raise LookupError(f"No replay session {session_id}")
        return self._session(r)

    def list_sessions(self):
        with self._connect() as c:
            rows = c.execute("SELECT * FROM replay_sessions ORDER BY created_at DESC, rowid DESC").fetchall()
        return [self._session(r) for r in rows]

    @staticmethod
    def _session(r) -> ReplaySession:
        from datetime import datetime

        return ReplaySession(id=r["id"], pair=r["pair"], start=datetime.fromisoformat(r["start_time"]),
                             end=datetime.fromisoformat(r["end_time"]),
                             clock=datetime.fromisoformat(r["clock"]),
                             step_timeframe=Timeframe(r["step_timeframe"]), name=r["name"])

    def save_prediction(self, p):
        d = asdict(p)
        for k, v in list(d.items()):
            if hasattr(v, "isoformat"):
                d[k] = v.isoformat()
            elif hasattr(v, "value"):
                d[k] = v.value
        with self._connect() as c:
            c.execute("""INSERT INTO predictions (id, session_id, made_at, body) VALUES (?,?,?,?)
                         ON CONFLICT(id) DO UPDATE SET body = excluded.body""",
                      (p.id, p.session_id, p.made_at.isoformat(), json.dumps(d)))

    def list_predictions(self, session_id=None):
        from datetime import datetime

        sql, args = "SELECT body FROM predictions", ()
        if session_id:
            sql, args = sql + " WHERE session_id = ?", (session_id,)
        with self._connect() as c:
            rows = c.execute(sql + " ORDER BY made_at", args).fetchall()
        out = []
        for r in rows:
            d = json.loads(r["body"])
            for k in ("made_at", "entry_time", "resolve_at", "exit_time"):
                if d.get(k):
                    d[k] = datetime.fromisoformat(d[k])
            d["timeframe"] = Timeframe(d["timeframe"])
            d["status"] = Status(d["status"])
            d["outcome"] = Outcome(d["outcome"]) if d["outcome"] else None
            out.append(Prediction(**d))
        return out
