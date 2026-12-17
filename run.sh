#!/usr/bin/env bash
# One command, end to end: ./run.sh 2025-03
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d .venv ]; then python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt; fi
exec .venv/bin/python -m squad run "$@"
