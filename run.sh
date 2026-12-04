#!/usr/bin/env bash
# No-Docker launcher: ./run.sh  (creates a venv, installs pinned deps, trains the model if missing, starts the API+UI)
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-python3}
if [ ! -d .venv ]; then "$PY" -m venv .venv; fi
. .venv/bin/activate
pip install -q -r requirements.txt
[ -f app/models/loss_model.txt ] || python -m app.train
echo "AquaSentinel → http://localhost:${PORT:-8000}   (health: /health, readiness: /ready, metrics: /metrics)"
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
