"""Settings read from environment variables (see .env.example)."""
import os

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://forex:forex@127.0.0.1:5432/forex")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
DEMO_MODE = os.getenv("FOREX_DEMO", "").strip().lower() in ("1", "true", "yes")

# FOREX_MODE: "demo" (synthetic data in memory), "local" (real data files + SQLite journal,
# no Docker) or "postgres" (TimescaleDB). FOREX_DEMO=1 is kept as a shortcut for demo.
MODE = os.getenv("FOREX_MODE", "").strip().lower() or ("demo" if DEMO_MODE else "postgres")
# Neon/Vercel name it DATABASE_URL; some integrations use POSTGRES_URL.
DATABASE_URL = (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")
                or ("" if os.getenv("VERCEL") else DATABASE_URL))  # hosted: never fall back to localhost
DATA_DIR = os.getenv("FOREX_DATA_DIR", os.path.join(os.path.dirname(os.path.dirname(__file__)), "data"))
