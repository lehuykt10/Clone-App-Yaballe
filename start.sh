#!/usr/bin/env bash
# Mac/Linux: ./start.sh, then open http://localhost:8000
set -e
cd "$(dirname "$0")/backend"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install -q -r requirements.txt
exec .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
