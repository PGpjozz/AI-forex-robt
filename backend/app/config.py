"""Settings read from environment variables (see .env.example)."""
import os

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://forex:forex@localhost:5432/forex")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
DEMO_MODE = os.getenv("FOREX_DEMO", "").strip().lower() in ("1", "true", "yes")
