# CHANGELOG.md

All notable changes to this project are recorded here, most recent first. Format loosely follows [Keep a Changelog](https://keepachangelog.com/); dates are in `YYYY-MM-DD`.

## [Unreleased]

### Added — 2026-08-07 (Phase 1 Stage A — Project Scaffold)
- Repository scaffold covering infrastructure only — no business logic, no ORM tables, no auth, no frontend pages (explicit scope; see `DECISIONS.md` ADR-014):
  - **Backend** (`backend/`): FastAPI app with a versioned `api/v1` router; `pydantic-settings` configuration; structured JSON logging (`structlog`) with daily-rotating file handlers and request-logging middleware; global exception handlers producing a standard `APIResponse`/`APIError` response envelope; async SQLAlchemy engine/session management; empty declarative `Base` + Alembic migration tooling (zero tables/migrations); a generic `BaseRepository`. Implemented endpoints: `GET /api/v1/health` (liveness) and `GET /api/v1/health/ready` (Postgres + Redis readiness, degrades gracefully). Swagger UI at `/docs`, ReDoc at `/redoc`.
  - **Frontend** (`frontend/`): Next.js App Router, TypeScript strict mode, Tailwind CSS, ESLint + Prettier, `@/*` absolute imports, modular `src/{components,config,hooks,lib,types}` layout, typed environment config (`src/config/env.ts`), a `cn()` Tailwind class-merge utility. No pages beyond a placeholder root route.
  - **Database:** connection management + Alembic migration framework wired, zero tables (per explicit scope) — see `DATABASE.md`.
  - **Docker:** multi-stage `development`/`production` Dockerfiles for both services (`infra/docker/backend/Dockerfile`, `infra/docker/frontend/Dockerfile`); `docker-compose.yml` (dev stack: api, frontend, postgres+timescaledb, redis) and `docker-compose.prod.yml` (production-target overlay).
  - **Testing:** `pytest` + coverage (backend), `Vitest` + React Testing Library + coverage (frontend); scaffold-verification tests only.
  - **CI/CD:** `.github/workflows/ci.yml` — backend lint/type-check/test, frontend lint/type-check/test/build, Docker image build validation (production target) + `docker compose config` validation for both compose files.
  - **Tooling:** `.pre-commit-config.yaml` (black, isort, ruff, eslint, prettier); `scripts/bootstrap.sh` for first-time local environment setup.
- New architecture decisions: `DECISIONS.md` ADR-009 (Docker multi-stage dev/production targets) through ADR-014 (Phase 1 split into Stage A/Stage B).
- Documentation updated to match: `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ROADMAP.md`, `TASKS.md`, `DATABASE.md`, `TESTING.md`, `DEPLOYMENT.md`, `API_REFERENCE.md`, `CONTRIBUTING.md`, `DECISIONS.md`.

### Notes
- Phase 1 is split into Stage A (this entry — infrastructure only) and Stage B (auth + base schema, not started). Phase 1's original acceptance criteria (JWT-enforced protected route) is not yet met.
- Next milestone: Phase 1 Stage B — Authentication & Base Schema (see `ROADMAP.md`, `TASKS.md`), to begin only when explicitly instructed.

### Added — 2026-08-07 (Phase 0 — Planning & Architecture)
- Initial project planning and full documentation suite establishing the architecture for the AI Algorithmic Crypto Trading Platform, before any application code was written:
  - `CLAUDE.md` — operating manual for future development sessions.
  - `PROJECT_CONTEXT.md` — living status snapshot.
  - `ARCHITECTURE.md` — full system design (exchange-agnostic adapter layer, multi-source Decision Pipeline, non-bypassable Risk Engine, shared Backtest/Forward-Test/Live execution pipeline).
  - `TASKS.md` — granular, phase-organized task tracker.
  - `ROADMAP.md` — 19-phase delivery plan with objectives, deliverables, dependencies, acceptance criteria, and effort estimates.
  - `DECISIONS.md` — architecture decision records (exchange abstraction, decision pipeline authority model, Claude advisory-only role, shared backtest/live pipeline, tech stack choices).
  - `RISK_ENGINE.md` — risk engine specification (position sizing, exposure limits, circuit breakers, kill switch).
  - `DATABASE.md` — target schema (PostgreSQL + TimescaleDB) covering users/accounts, strategies, orders/trades/positions, decision audit log, forecasts, advisory opinions.
  - `API_REFERENCE.md` — planned endpoint catalog and API conventions.
  - `DEPLOYMENT.md` — target dev/staging/production deployment architecture.
  - `TESTING.md` — testing strategy and standards.
  - `SECURITY.md` — security policy, threat model, and controls.
  - `CONTRIBUTING.md` — contribution process and definition of done.
  - `README.md` — project overview and documentation map.

### Notes
- This release contains **documentation and architecture only** — no application code, infrastructure, or database exists yet.
- Next milestone: Phase 1 — Foundations (see `ROADMAP.md`), to begin only when explicitly instructed.
