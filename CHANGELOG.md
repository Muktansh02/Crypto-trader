# CHANGELOG.md

All notable changes to this project are recorded here, most recent first. Format loosely follows [Keep a Changelog](https://keepachangelog.com/); dates are in `YYYY-MM-DD`.

## [Unreleased]

### Added — 2026-08-07 (Core Domain & Database)
- Complete business domain model: 35 entities across identity/RBAC, exchange accounts & encrypted API credentials, wallets, portfolio, market reference data & partitioned time-series (candles/order-book snapshots), trading (orders/trades/positions), strategy & risk configuration, forecasting & AI advisory persistence, notifications, trading sessions & execution logs, audit logs, system settings/feature flags, analytics (backtests/forward-tests/performance metrics), trade journal, watchlists/favorites/market alerts. Full design rationale and ER diagram in `DATABASE.md`.
- `backend/app/db/models/` — SQLAlchemy 2.0 async ORM models, 18 modules, all constraints/indexes DB-enforced (not just app-level).
- `backend/alembic/` — 3 migrations (initial schema, time partitions, RBAC seed), full `upgrade`/`downgrade` round-trip verified.
- `backend/app/repositories/` — generic `BaseRepository[T]` CRUD + typed repositories per entity.
- `backend/app/db/session.py` — async engine with connection pooling, `transaction()` unit-of-work, transient-error retry (`tenacity`).
- `backend/app/domain/schemas/` — Pydantic Create/Read schema pairs per entity (validation, serialization, type safety).
- `backend/app/core/security.py` — `CredentialCipher` (Fernet envelope encryption for exchange API credentials — never stored plaintext) and Argon2 password hashing.
- `backend/tests/` — 65 passing tests (unit: schema validation; integration: migrations, repository CRUD, relationship/constraint enforcement) against real PostgreSQL 16.
- `.gitignore` (new — did not previously exist) covering secrets, Python/Poetry artifacts, and future frontend build output.
- 5 new ADRs in `DECISIONS.md` (ADR-009 through ADR-013): shared `test_runs` table for Backtest/Forward-Test, unified `wallets` table for Demo/Live, native-partitioning-as-TimescaleDB-interim, normalized `strategy_parameters`, and the native-ENUM-vs-varchar representation strategy for enumerated columns.

### Fixed
- SQLAlchemy's default `Enum` column type stores the Python member's *name* (`'DEMO'`), not its `.value` (`'demo'`) — broke every `server_default` and plain string comparison against an enum column. Fixed centrally via `values_callable` in `Base.type_annotation_map`, with a regression test.

### Notes
- Core domain and database layer only — no exchange integration, trading logic, or AI advisory logic exists yet (per the instruction that produced this work). See `PROJECT_CONTEXT.md` for a note on how this maps (or doesn't) to `ROADMAP.md`'s phase numbering.
- TimescaleDB is not provisioned in this environment; `candles`/`order_book_snapshots` use native PostgreSQL RANGE partitioning as an interim (ADR-011).

### Added — 2026-08-07 (Planning)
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
