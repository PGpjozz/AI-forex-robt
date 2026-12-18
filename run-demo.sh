#!/usr/bin/env bash
# Forex Pattern Lab - demo launcher for macOS/Linux (synthetic data, no database).
set -euo pipefail
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "Install Python 3.10+ first."; exit 1; }
command -v npm >/dev/null || { echo "Install Node.js (LTS) first."; exit 1; }
[ -x backend/.venv/bin/python ] || python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install --disable-pip-version-check -q -r backend/requirements.txt
[ -d frontend/node_modules ] || (cd frontend && npm install --no-audit --no-fund)
(cd backend && FOREX_DEMO=1 .venv/bin/python -m uvicorn app.main:app --port 8000) &
BACK=$!
(cd frontend && npm run dev) &
FRONT=$!
trap 'kill $BACK $FRONT 2>/dev/null' EXIT INT TERM
sleep 6
echo "Open http://localhost:5173  (Ctrl+C to stop)"
( command -v open >/dev/null && open http://localhost:5173 ) || ( command -v xdg-open >/dev/null && xdg-open http://localhost:5173 ) || true
wait
