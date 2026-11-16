#!/usr/bin/env bash
set -euo pipefail
# This script lives in scripts/, so the project is one level up.
cd "$(dirname "$0")/.."
[ -d .venv ] || python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt
[ -f .env ] && set -a && . ./.env && set +a
exec uvicorn backend.app:app --host 127.0.0.1 --port 8000 --reload
