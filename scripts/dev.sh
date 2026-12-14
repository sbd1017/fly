#!/bin/bash
# Local preview with SYNTHETIC data only: http://127.0.0.1:8784/fly/  phrase: correct horse battery staple
set -euo pipefail
cd "$(dirname "$0")/.."
export FLY_ENV=development FLY_DATA_DIR="$PWD/var-dev" FLY_SECURE_COOKIES=0 FLY_PORT="${PORT:-8784}"
mkdir -p var-dev
if [ ! -f var-dev/fly.sqlite3 ]; then
  .venv/bin/python -m fly.cli seed-dev
  .venv/bin/python -c "from fly import auth; from fly.config import load_settings; auth.write_phrase_hash(load_settings().phrase_file, 'correct horse battery staple')"
fi
exec .venv/bin/python -m fly.serve
