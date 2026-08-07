# Backend — Crypto Trader API

FastAPI backend for the AI Algorithmic Crypto Trading Platform. See the
repository root docs (`../CLAUDE.md`, `../ARCHITECTURE.md`, `../DATABASE.md`)
for full context — this file only covers running the backend locally.

## Requirements

- Python 3.12+
- [`uv`](https://docs.astral.sh/uv/) for dependency management
- PostgreSQL 16 (+ TimescaleDB extension) and Redis 7 — provided via the root
  `docker-compose.yml`, or run locally and point `.env` at them.

## Setup

```bash
cd backend
uv venv --python 3.12 .venv
source .venv/bin/activate
uv pip install -e ".[dev]"
cp .env.example .env
```

## Running

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc
- Liveness: http://localhost:8000/api/v1/health
- Readiness: http://localhost:8000/api/v1/health/ready

## Testing

```bash
pytest                 # full suite with coverage
pytest -m unit          # unit tests only, no infra required
```

## Linting & Formatting

```bash
ruff check .
black --check .
isort --check-only .
mypy app
```

## Database Migrations

```bash
alembic revision --autogenerate -m "description"
alembic upgrade head
```

No tables exist yet — see `../DATABASE.md` for the target schema and which
phase introduces it.
