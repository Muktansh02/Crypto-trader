# PROJECT_CONTEXT.md — Current Snapshot

This file is a living status snapshot. Update it at the end of every work session so the next session (Claude or human) can resume without re-deriving context. For narrative history of decisions, see `DECISIONS.md`; for the phase plan, see `ROADMAP.md`; for granular tasks, see `TASKS.md`.

**Last updated:** 2026-08-07
**Updated by:** Phase 1 Stage A session (Claude) — project scaffold

---

## Current Architecture

Full detail in `ARCHITECTURE.md`. Summary: Python/FastAPI backend, React/Next.js/TypeScript frontend, PostgreSQL + TimescaleDB, Redis. Exchange-agnostic core via an `IExchangeAdapter` interface, with CoinDCX as the first implementation. All trade decisions pass through a single Decision Pipeline (technical indicators + forecasting models + deterministic strategies + optional Claude advisory) gated by a mandatory Risk Engine before reaching the Execution Engine. Backtesting, Forward Testing, and Live Trading share the same pipeline and differ only in the execution adapter (simulated vs. real). None of the trading-specific pieces (adapters, strategies, risk engine, decision pipeline) exist yet — see "Pending Work" below.

## Completed Work

- **Phase 0:** Project planning and full documentation suite (`CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `TASKS.md`, `CHANGELOG.md`, `README.md`, `DECISIONS.md`, `ROADMAP.md`, `SECURITY.md`, `RISK_ENGINE.md`, `API_REFERENCE.md`, `DATABASE.md`, `DEPLOYMENT.md`, `TESTING.md`, `CONTRIBUTING.md`).
- **Phase 1 Stage A — Project Scaffold** (this session): infrastructure only, zero business logic, per `DECISIONS.md` ADR-014.
  - **Backend** (`backend/`): FastAPI app (`app/main.py`) with a versioned `api/v1` router, `pydantic-settings` config (`app/core/config.py`), structured JSON logging with daily rotation (`app/core/logging.py`), request-logging middleware, global exception handlers + standard `APIResponse`/`APIError` envelope (`app/core/exceptions.py`, `app/core/responses.py`), async SQLAlchemy engine/session (`app/db/session.py`), an empty declarative `Base` + Alembic wiring (zero tables/migrations), a generic `BaseRepository`. `/api/v1/health` and `/api/v1/health/ready` are live; Swagger at `/docs`, ReDoc at `/redoc`.
  - **Frontend** (`frontend/`): Next.js App Router + TypeScript strict + Tailwind CSS, ESLint + Prettier, `@/*` absolute imports, modular `src/{components,config,hooks,lib,types}` structure. No pages beyond a placeholder root route (`Do NOT create pages yet` was explicit scope for this session).
  - **Docker**: multi-stage `development`/`production` Dockerfiles for both services (`infra/docker/`), `docker-compose.yml` (dev stack: api, frontend, postgres, redis) and `docker-compose.prod.yml` (production-target overlay).
  - **Testing**: `pytest` + coverage (backend, 4 scaffold tests), `Vitest` + React Testing Library + coverage (frontend, 3 scaffold tests).
  - **CI**: `.github/workflows/ci.yml` — lint/type-check/test for both apps, frontend build, Docker image builds (production target) + `docker compose config` validation.
  - **Tooling**: `.pre-commit-config.yaml` (black/isort/ruff + eslint/prettier), `scripts/bootstrap.sh` for first-time local setup.
  - New architecture decisions recorded: `DECISIONS.md` ADR-009 through ADR-014 (Docker build-target strategy, standard response envelope, `uv` dependency management, Hatchling build backend, CI workflow location, the Phase 1 stage split).

## Pending Work

- **Phase 1 Stage B — Authentication & Base Schema** (immediate next step): JWT issuance/refresh, password hashing, RBAC scaffolding (`admin`/`trader`/`viewer`), and the first Alembic migration (`users`, `roles`/`user_roles`, `accounts`). See `TASKS.md` for the checklist.
- Everything in `ROADMAP.md` Phases 2–19 — nothing started.

## Next Milestone

**Phase 1 Stage B — Authentication & Base Schema.** Only start when explicitly instructed. Once done, Phase 1's original acceptance criteria (JWT-enforced protected route) is fully met and Phase 2 (Exchange Integration Layer) can begin.

## Database Status

Connection management and Alembic migration tooling exist (`backend/app/db/`, `backend/alembic.ini`); zero tables, zero migrations — deliberate scope for Stage A. Schema is **designed** in `DATABASE.md`; Stage B implements the first three tables.

## API Status

Versioned FastAPI app running with a standard response envelope. Implemented: `GET /api/v1/health`, `GET /api/v1/health/ready`. Everything else in `API_REFERENCE.md` remains **Planned**.

## Deployment Status

Local dev (`docker compose up`) and CI are implemented and verified — see `DEPLOYMENT.md` §2–3. Staging/production (Kubernetes or managed platform, backups, rollback) remain target design, per `DEPLOYMENT.md` §4 onward — nothing provisioned.

## Testing Status

Tooling implemented: `pytest` (backend) and `Vitest` + React Testing Library (frontend), both with coverage reporting, both wired into CI. Only scaffold-verification tests exist (health endpoints, the `cn` utility) — no business logic to test yet. See `TESTING.md`.

## Current Blockers

None technical. Open decisions tracked in `DECISIONS.md` "Open Questions":
- Background job framework: Celery vs Arq (needed by Phase 3, not blocking Stage B).
- Model registry approach for the Forecasting Engine (Phase 8).
- Exact signal-aggregation weighting formula (Phase 10).
- Frontend state-management library (Phase 14).
- Production container orchestration target (Phase 18).

## How to Resume

1. Read `CLAUDE.md`, then this file, then `TASKS.md`.
2. Confirm scope with the user before starting Phase 1 Stage B — do not silently expand scope into Phase 2+ (exchange integration) or add business logic without instruction.
3. `scripts/bootstrap.sh` sets up both apps locally; `docker compose up` brings up the full dev stack.
4. Follow the git workflow in `CONTRIBUTING.md` / `CLAUDE.md` §7 for every subsequent change.
