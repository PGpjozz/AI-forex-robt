"""Single-user password login.

- APP_PASSWORD set  -> every API call except /health and /auth/* needs a login cookie.
- On Vercel without APP_PASSWORD -> everything is locked (never public by accident).
- Locally without APP_PASSWORD   -> open, as before.
The cookie is an HMAC-signed expiry time; the signing key is derived from
APP_PASSWORD (plus optional SESSION_SECRET), so changing the password logs everyone out.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

COOKIE = "fpl_session"
MAX_AGE = 30 * 24 * 3600
OPEN_PATHS = ("/health", "/auth/login", "/auth/logout", "/auth/status")

router = APIRouter(prefix="/auth", tags=["auth"])
_failures: dict[str, list[float]] = {}


def password() -> str:
    return os.getenv("APP_PASSWORD", "")


def on_hosting() -> bool:
    return bool(os.getenv("VERCEL"))


def required() -> bool:
    return bool(password()) or on_hosting()


def _key() -> bytes:
    return hashlib.sha256(f"fpl|{password()}|{os.getenv('SESSION_SECRET', '')}".encode()).digest()


def make_token(now: float | None = None) -> str:
    exp = str(int((now or time.time()) + MAX_AGE))
    sig = hmac.new(_key(), exp.encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def valid(token: str | None, now: float | None = None) -> bool:
    if not token or "." not in token or not password():
        return False
    exp, sig = token.split(".", 1)
    good = hmac.new(_key(), exp.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, good) and exp.isdigit() and int(exp) > (now or time.time())


async def middleware(request: Request, call_next):
    path = request.url.path.rstrip("/")
    if request.method == "OPTIONS" or path.endswith(OPEN_PATHS) or not required():
        return await call_next(request)
    if not password():
        return JSONResponse({"detail": "Locked: set APP_PASSWORD in the hosting settings."}, 503)
    if not valid(request.cookies.get(COOKIE)):
        return JSONResponse({"detail": "Please log in."}, 401)
    return await call_next(request)


class LoginIn(BaseModel):
    password: str


@router.get("/status")
def status(request: Request):
    return {"auth_required": required(), "configured": bool(password()),
            "authenticated": (not required()) or valid(request.cookies.get(COOKIE))}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    ip = request.client.host if request.client else "?"
    recent = [t for t in _failures.get(ip, []) if t > time.time() - 600]
    if len(recent) >= 10:
        raise HTTPException(429, "Too many attempts. Wait 10 minutes.")
    if not password():
        raise HTTPException(503, "No password set yet: add APP_PASSWORD in the hosting settings.")
    if not hmac.compare_digest(body.password.encode(), password().encode()):
        _failures[ip] = recent + [time.time()]
        time.sleep(0.5)
        raise HTTPException(401, "Wrong password.")
    _failures.pop(ip, None)
    response.set_cookie(COOKIE, make_token(), max_age=MAX_AGE, httponly=True,
                        secure=request.url.scheme == "https" or on_hosting(), samesite="lax", path="/")
    return {"ok": True}


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}
