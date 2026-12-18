"""Vercel entrypoint: the backend API under /api; the built frontend in public/ is
served by Vercel's CDN at /. Locally you don't need this file (use the .bat launchers)."""
import os
import sys
from contextlib import asynccontextmanager

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "backend"))
os.environ.setdefault("FOREX_MODE", "postgres")

from fastapi import FastAPI  # noqa: E402

from app import main as backend  # noqa: E402


@asynccontextmanager
async def lifespan(_app: FastAPI):
    backend.try_setup()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/api", backend.app)
