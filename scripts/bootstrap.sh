#!/usr/bin/env bash
# Bootstrap a local development environment for both backend and frontend.
# Usage: ./scripts/bootstrap.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "== Backend =="
cd "$ROOT_DIR/backend"
if ! command -v uv >/dev/null 2>&1; then
  echo "uv is required: https://docs.astral.sh/uv/" >&2
  exit 1
fi
uv venv --python 3.12 .venv
uv pip install -e ".[dev]"
[ -f .env ] || cp .env.example .env

echo "== Frontend =="
cd "$ROOT_DIR/frontend"
npm install
[ -f .env.local ] || cp .env.example .env.local

echo
echo "Done. Next steps:"
echo "  docker compose up          # start Postgres + Redis + API + frontend"
echo "  cd backend && source .venv/bin/activate && pytest"
echo "  cd frontend && npm test"
