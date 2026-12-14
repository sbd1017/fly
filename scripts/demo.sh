#!/bin/bash
# Local preview of the public demo (made-up traveller, no sign-in, read-only): http://127.0.0.1:8789/fly/
# Starts from a fresh database every time, as the nightly reset does.
set -euo pipefail
cd "$(dirname "$0")/.."
export FLY_ENV=development FLY_DEMO=1 FLY_DATA_DIR="$PWD/var-demo" FLY_SECURE_COOKIES=0 FLY_PORT="${PORT:-8789}"
rm -rf var-demo && mkdir -p var-demo
.venv/bin/python -m fly.cli demo-seed
exec .venv/bin/python -m fly.serve
