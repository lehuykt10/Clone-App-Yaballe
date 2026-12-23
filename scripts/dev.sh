#!/usr/bin/env bash
# One command to run everything locally: API, worker and web app.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d backend/.venv ]; then
  python3 -m venv backend/.venv
  backend/.venv/bin/pip install -q -r backend/requirements.txt
fi
if [ ! -f backend/.env ]; then
  secret=$(python3 -c "import secrets; print(secrets.token_hex(32))")
  sed "s/^SECRET_KEY=.*/SECRET_KEY=$secret/" backend/.env.example > backend/.env
  echo "Created backend/.env"
fi
[ -d frontend/node_modules ] || (cd frontend && npm ci)

trap 'kill $(jobs -p) 2>/dev/null' EXIT INT TERM
(cd backend && exec .venv/bin/uvicorn main:app --port 8000) &
(cd backend && exec .venv/bin/python -m jobs.worker) &
(cd frontend && exec node_modules/.bin/next dev --port 3000) &
wait
