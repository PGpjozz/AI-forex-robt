"""Password login: locked when hosted, open locally unless a password is set."""
import time

import pytest
from fastapi.testclient import TestClient

from app import auth


@pytest.fixture
def client(monkeypatch):
    from app.api import replay as replay_api
    from app.data.store import InMemoryCandleStore
    from app.data.time_gate import TimeGate
    from app.main import app
    from app.replay.engine import ReplayEngine
    from app.replay.repository import InMemoryJournalRepo

    replay_api.set_engine(ReplayEngine(TimeGate(InMemoryCandleStore()), InMemoryJournalRepo()))
    auth._failures.clear()
    return TestClient(app)


def test_open_locally_without_password(client, monkeypatch):
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    assert client.get("/replay/sessions").status_code == 200
    assert client.get("/auth/status").json() == {"auth_required": False, "configured": False,
                                                 "authenticated": True}


def test_hosted_without_password_is_locked(client, monkeypatch):
    monkeypatch.delenv("APP_PASSWORD", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    r = client.get("/replay/sessions")
    assert r.status_code == 503 and "APP_PASSWORD" in r.json()["detail"]
    assert client.get("/health").status_code == 200
    assert client.post("/auth/login", json={"password": "x"}).status_code == 503


def test_login_flow(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "correct horse")
    assert client.get("/replay/sessions").status_code == 401
    assert client.post("/auth/login", json={"password": "wrong"}).status_code == 401
    r = client.post("/auth/login", json={"password": "correct horse"})
    assert r.status_code == 200 and auth.COOKIE in r.cookies
    assert client.get("/replay/sessions").status_code == 200
    assert client.get("/auth/status").json()["authenticated"] is True
    client.post("/auth/logout")
    client.cookies.clear()
    assert client.get("/replay/sessions").status_code == 401


def test_changing_password_invalidates_cookie(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "one")
    tok = auth.make_token()
    assert auth.valid(tok)
    monkeypatch.setenv("APP_PASSWORD", "two")
    assert not auth.valid(tok)


def test_tampered_and_expired_tokens(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "pw")
    tok = auth.make_token()
    exp, sig = tok.split(".")
    assert not auth.valid(f"{int(exp) + 999}.{sig}")
    assert not auth.valid(auth.make_token(now=time.time() - auth.MAX_AGE - 10))
    assert not auth.valid("garbage") and not auth.valid(None)


def test_brute_force_limit(client, monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", "pw")
    monkeypatch.setattr(auth.time, "sleep", lambda s: None)
    for _ in range(10):
        assert client.post("/auth/login", json={"password": "no"}).status_code == 401
    assert client.post("/auth/login", json={"password": "pw"}).status_code == 429
