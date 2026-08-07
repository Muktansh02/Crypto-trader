# PROJECT_CONTEXT.md — Current Snapshot

This file is a living status snapshot. Update it at the end of every work session so the next session (Claude or human) can resume without re-deriving context. For narrative history of decisions, see `DECISIONS.md`; for the phase plan, see `ROADMAP.md`; for granular tasks, see `TASKS.md`.

**Last updated:** 2026-08-07
**Updated by:** Core Domain & Database session (Claude)

---

## A note on phase numbering

The instruction that produced the work described below labeled it **"Phase 2: Core Domain & Database."** That label does not match `ROADMAP.md`'s own numbering — `ROADMAP.md` Phase 1 is "Foundations" (which includes "base DB schema: users, accounts, roles") and Phase 2 is "Exchange Integration Layer." What was actually built is best understood as a **much-expanded version of `ROADMAP.md` Phase 1's database item** — the full 35-entity domain model, not just `users`/`accounts`/`roles` — plus the repository/schema layers Phase 1 also calls for, but **not** the rest of Phase 1 (no FastAPI app, no JWT auth, no CI/CD skeleton yet). Do not assume "Phase 2" here means `ROADMAP.md`'s Phase 2; do not assume Phase 1 is fully done either. Treat this session's work as its own unit: "Core Domain & Database," complete; `ROADMAP.md` Phase 1's remaining items and Phase 2 (Exchange Integration) both still pending.

## Current Architecture

Full detail in `ARCHITECTURE.md`. Summary: Python/FastAPI backend, React/Next.js/TypeScript frontend, PostgreSQL + TimescaleDB, Redis. Exchange-agnostic core via an `IExchangeAdapter` interface, with CoinDCX as the first implementation. All trade decisions pass through a single Decision Pipeline (technical indicators + forecasting models + deterministic strategies + optional Claude advisory) gated by a mandatory Risk Engine before reaching the Execution Engine. Backtesting, Forward Testing, and Live Trading share the same pipeline and differ only in the execution adapter (simulated vs. real).

## Completed Work

- Project planning and full documentation suite: `CLAUDE.md`, `PROJECT_CONTEXT.md` (this file), `ARCHITECTURE.md`, `TASKS.md`, `CHANGELOG.md`, `README.md`, `DECISIONS.md`, `ROADMAP.md`, `SECURITY.md`, `RISK_ENGINE.md`, `API_REFERENCE.md`, `DATABASE.md`, `DEPLOYMENT.md`, `TESTING.md`, `CONTRIBUTING.md`.
- **Core Domain & Database** (this session): the complete business domain — 35 entities across identity/RBAC, exchange accounts & encrypted credentials, wallets, portfolio, market reference data & time-series candles/order-book snapshots, trading (orders/trades/positions), strategy & risk configuration, forecasting & AI advisory persistence, notifications, trading sessions & execution logs, audit logs, system settings/feature flags, analytics (backtests/forward-tests/performance metrics), trade journal, and watchlists/favorites/alerts. Implemented as:
  - SQLAlchemy 2.0 async ORM models (`backend/app/db/models/`, 18 modules).
  - 3 Alembic migrations (initial schema, time partitions, RBAC seed) — full `upgrade head` / `downgrade base` round-trip verified.
  - Repository layer (`backend/app/repositories/`) — generic `BaseRepository[T]` CRUD + typed subclasses per entity.
  - DB service layer (`backend/app/db/session.py`) — connection pooling, `transaction()` unit-of-work, transient-error retry.
  - Pydantic domain schemas (`backend/app/domain/schemas/`) — Create/Read pairs, validation mirroring DB constraints.
  - Encryption (`CredentialCipher`, Fernet) for exchange API credentials; Argon2 password hashing.
  - 65 passing tests (unit: schema validation; integration: migrations, repositories, relationships/constraints) against a real local PostgreSQL 16 instance.
  - Full detail, including the ER diagram and every design decision's rationale, is in `DATABASE.md`.

## Pending Work

- `ROADMAP.md` Phase 1's remaining items: FastAPI app scaffolding (`app/main.py`, `app/api/`), CI/CD skeleton, JWT auth issuance/refresh, pre-commit hooks.
- `ROADMAP.md` Phases 2–19, all not started: Exchange Integration Layer (CoinDCX adapter), Market Data ingestion, Strategy Engine, Risk Engine *logic* (the risk schema exists; the engine that evaluates it does not), Execution Engine, Backtesting Engine, Forecasting Engine, AI Advisory Layer, Decision Pipeline, Forward Testing runner, Live Trading enablement, Portfolio/Analytics services, Frontend Dashboard, Notifications delivery, Observability, Security Hardening, Production Deployment.

## Next Milestone

Unclear until the user gives further instruction — options are (a) finish the remaining `ROADMAP.md` Phase 1 items (app scaffolding, auth, CI/CD), or (b) proceed straight to `ROADMAP.md` Phase 2 (Exchange Integration Layer) since the database layer it depends on now exists. Confirm with the user rather than assuming.

## Database Status

**Implemented.** PostgreSQL 16, 35 tables, 3 migrations, full repository/schema layers, 65 passing tests. See `DATABASE.md` for the complete design (ER diagram, every table's purpose and constraints, partitioning strategy, security controls). TimescaleDB itself is not provisioned in this environment — `candles`/`order_book_snapshots` use native PostgreSQL partitioning as an interim (ADR-011).

## API Status

Not created. Endpoint catalog structure defined in `API_REFERENCE.md`; no endpoints implemented. No FastAPI app exists yet — the database layer has no HTTP surface.

## Deployment Status

Not created. Target dev (`docker-compose`) and production (containers on Kubernetes or managed platform) environments are specified in `DEPLOYMENT.md`; nothing has been provisioned. This session used a local PostgreSQL 16 instance directly (no `docker-compose.yml` exists yet).

## Testing Status

**Partially implemented.** 65 tests exist for the database layer (`backend/tests/unit/`, `backend/tests/integration/`) — see `DATABASE.md` §11 for how to run them. No tests exist yet for anything outside the database layer, because nothing else is implemented. Overall testing strategy, tooling, and coverage expectations remain as defined in `TESTING.md`.

## Current Blockers

None technical for continuing database-adjacent work. Open decisions (tracked in `DECISIONS.md` "Open Questions"):
- Background job framework: Celery vs Arq.
- Model registry approach for the Forecasting Engine.
- Exact signal-aggregation weighting formula for the Decision Pipeline.
- Frontend state-management library.
- Production container orchestration target.
- **TimescaleDB provisioning** (new) — needed before Phase 3 (Market Data & Storage) implements continuous aggregates/retention policies that assume the extension; `candles`/`order_book_snapshots` work today via native partitioning (ADR-011) but that's an interim, not the target state.

## How to Resume

1. Read `CLAUDE.md`, then this file, then `TASKS.md`, then `DATABASE.md` for the database layer specifically.
2. Confirm scope with the user before starting the next phase of implementation — do not assume which `ROADMAP.md` phase comes next (see "A note on phase numbering" above).
3. To stand up the database locally: `cd backend && poetry install && cp .env.example .env` (fill in `DB_PASSWORD`/`CREDENTIALS_ENCRYPTION_KEY`) `&& poetry run alembic upgrade head`. To run tests: `poetry run pytest` (needs a `crypto_trader_test` database reachable with the same credentials).
4. Follow the git workflow in `CONTRIBUTING.md` / `CLAUDE.md` §7 for every subsequent change.
