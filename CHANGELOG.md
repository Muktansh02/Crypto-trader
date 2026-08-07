# CHANGELOG.md

All notable changes to this project are recorded here, most recent first. Format loosely follows [Keep a Changelog](https://keepachangelog.com/); dates are in `YYYY-MM-DD`.

## [Unreleased]

### Added — 2026-08-07 — Authentication, User Management & Secure API Credential Vault
Backend application code (`backend/`, Python 3.12, FastAPI, SQLAlchemy 2.0 async, Alembic) — the first application code in this repository, covering `ROADMAP.md` Phase 1 (Foundations) plus Phase 2's credential-vault deliverable. CoinDCX/exchange integration itself is explicitly out of scope.

- **User Management**: `users` table (profile, preferences, account status lifecycle, soft delete), `user_settings` (centralized notification/dashboard/trading/risk/AI/forecasting preferences).
- **Authentication**: JWT access tokens + server-tracked rotating/revocable refresh tokens (`DECISIONS.md` ADR-010), Argon2id password hashing, enforced password policy, account lockout on repeated failed logins, rate limiting on `/auth/*`, email verification and password reset flows (behind a swappable `EmailSender` port), logout and logout-everywhere.
- **RBAC**: permission-based authorization with DB-editable role bundles (`admin`/`trader`/`viewer`), seeded at startup (`DECISIONS.md` ADR-009).
- **Secure API Credential Vault**: per-record envelope encryption (AES-256-GCM data keys wrapped by a versioned master key), credential versioning/rotation, dedicated audit trail, masked-only API responses, multi-exchange-ready (`coindcx`/`binance`/`kraken`/`coinbase`/`bybit`/`okx`) without an architecture change (`DECISIONS.md` ADR-011).
- **Admin foundation**: role/permission management, user activation/suspension, audit log review (API only, no dashboard UI).
- **Security infrastructure**: structured JSON logging with request-ID correlation, security headers middleware, CORS allowlist, Pydantic validation at every API boundary, CSRF helper reserved but unwired (`DECISIONS.md` ADR-012), OAuth schema reserved but unwired (`DECISIONS.md` ADR-013).
- **Versioned REST API** (`/api/v1/...`): auth, user profile, settings, credentials, admin, health/readiness.
- **Tests**: 65 tests (unit + integration against real PostgreSQL), 80% line coverage; `ruff`/`black`/`isort`/`mypy --strict` all clean.
- **Infra**: `backend/Dockerfile`, root `docker-compose.yml` (api + postgres/timescaledb + redis), `.github/workflows/backend-ci.yml`.
- Documentation updated: `CLAUDE.md`, `PROJECT_CONTEXT.md`, `SECURITY.md`, `DATABASE.md`, `API_REFERENCE.md`, `DECISIONS.md` (ADR-009 through ADR-013), `TASKS.md`.

### Known gaps (see `SECURITY.md` §13)
- MFA (TOTP) not implemented — schema only.
- No bootstrap path for the first admin user.
- Docker image build not verified end-to-end (sandbox network restriction, not a code issue).
- Secrets-scanning not yet wired into CI (dependency scanning is, but non-blocking).

### Added — 2026-08-07 — Initial planning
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
- This initial entry contained **documentation and architecture only** — no application code, infrastructure, or database existed yet. Superseded by the Authentication/Vault entry above.
- Next milestone (as of the most recent entry above): Phase 2 — Exchange Integration Layer (CoinDCX adapter), to begin only when explicitly instructed.
