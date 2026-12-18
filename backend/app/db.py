"""Shared PostgreSQL connection pools (one per connection string, per process).

Serverless hosts (Vercel) reuse a warm process across requests, so a small pool
saves a TLS handshake on every query. prepare_threshold=None keeps it compatible
with transaction-mode poolers such as Neon's "-pooler" endpoint.
"""
from __future__ import annotations

import threading

_pools: dict[str, object] = {}
_lock = threading.Lock()


def pool(dsn: str):
    from psycopg_pool import ConnectionPool

    with _lock:
        p = _pools.get(dsn)
        if p is None:
            p = ConnectionPool(dsn, min_size=0, max_size=4, open=True, timeout=20,
                               kwargs={"prepare_threshold": None, "connect_timeout": 10},
                               max_idle=120, check=ConnectionPool.check_connection)
            _pools[dsn] = p
        return p


def close_all() -> None:
    with _lock:
        for p in _pools.values():
            p.close(timeout=1)
        _pools.clear()
