# PROJECT_CONTEXT.md — Current Snapshot

This file is a living status snapshot. Update it at the end of every work session so the next session (Claude or human) can resume without re-deriving context. For narrative history of decisions, see `DECISIONS.md`; for the phase plan, see `ROADMAP.md`; for granular tasks, see `TASKS.md`.

**Last updated:** 2026-08-07
**Updated by:** Authentication, User Management & Secure API Credential Vault session (Claude)

---

## Current Architecture

Full detail in `ARCHITECTURE.md`. Summary: Python/FastAPI backend, React/Next.js/TypeScript frontend, PostgreSQL + TimescaleDB, Redis. Exchange-agnostic core via an `IExchangeAdapter` interface, with CoinDCX as the first implementation. All trade decisions pass through a single Decision Pipeline (technical indicators + forecasting models + deterministic strategies + optional Claude advisory) gated by a mandatory Risk Engine before reaching the Execution Engine. Backtesting, Forward Testing, and Live Trading share the same pipeline and differ only in the execution adapter (simulated vs. real).

**This session's addition:** the backend's auth/identity/security foundation — the layer everything else (including the exchange adapter layer) will sit on top of. No exchange integration, no trading logic, no frontend.

## Completed Work

- Project planning and full documentation suite (prior session): `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `TASKS.md`, `CHANGELOG.md`, `README.md`, `DECISIONS.md`, `ROADMAP.md`, `SECURITY.md`, `RISK_ENGINE.md`, `API_REFERENCE.md`, `DATABASE.md`, `DEPLOYMENT.md`, `TESTING.md`, `CONTRIBUTING.md`.
- **Backend application scaffolding** (`backend/`, Python 3.12, FastAPI, SQLAlchemy 2.0 async, Alembic, `pyproject.toml`), matching `CLAUDE.md` §6.
- **User Management**: `users` table with profile fields (name, timezone, currency/theme preference), account status lifecycle, soft delete, `created_at`/`updated_at`.
- **RBAC**: permission-based authorization (`admin`/`trader`/`viewer` roles as DB-editable permission bundles), seeded at startup, enforced via `require_permission()` FastAPI dependencies. See `DECISIONS.md` ADR-009.
- **Authentication**: registration, login, JWT access tokens + rotating/revocable refresh tokens (logout, logout-everywhere, reuse detection), Argon2id password hashing, enforced password policy, account lockout after repeated failed logins, rate limiting on `/auth/*`, email verification and password reset flows (behind a swappable `EmailSender` port — no real email delivery yet). See `DECISIONS.md` ADR-010.
- **Secure API Credential Vault**: envelope-encrypted exchange credential storage (AES-256-GCM data keys wrapped by a versioned master key), credential versioning/rotation, per-credential audit trail, masked-only API responses, ready for CoinDCX/Binance/Kraken/Coinbase/Bybit/OKX without an architecture change. See `DECISIONS.md` ADR-011.
- **Settings module**: centralized per-user settings (notification/dashboard/trading/risk/AI/forecasting preference groups).
- **Admin foundation**: role/permission management, user activation/suspension, audit log review — API only, no dashboard UI (not required this phase).
- **Security**: structured JSON logging with request-ID correlation, security headers middleware, CORS allowlist, Pydantic input validation at every API boundary, CSRF helper reserved but unwired (bearer-only API — `DECISIONS.md` ADR-012), OAuth schema reserved but unwired (`DECISIONS.md` ADR-013).
- **Versioned REST API** (`/api/v1/...`): auth, user profile, settings, credentials, admin, health — see `API_REFERENCE.md`.
- **Tests**: 65 tests (`backend/tests/unit`, `backend/tests/integration`) covering security primitives, encryption, password policy, rate limiting, and full API flows (auth, users, settings, credentials, admin, repositories) against a real PostgreSQL instance — 80% line coverage.
- **Tooling**: `ruff`, `black`, `isort`, `mypy --strict` all clean over `backend/app`; Alembic migration verified against the models (`alembic check` reports no drift).
- **Docker/CI**: `backend/Dockerfile`, root `docker-compose.yml` (api + postgres/timescaledb + redis), `.github/workflows/backend-ci.yml`. Docker build itself is unverified in this session's sandbox — see Current Blockers.

## Pending Work

Everything in `ROADMAP.md` Phase 2 onward except the credential-vault slice already done. Immediate next step: **Phase 2 — Exchange Integration Layer** (`IExchangeAdapter`, `CoinDCXAdapter`), when explicitly instructed. See `TASKS.md` for the granular list, and `CLAUDE.md` §9 "Known Issues" for gaps that should probably be closed first (no admin-bootstrap path, no MFA).

## Next Milestone

**Phase 2 — Exchange Integration Layer** (per `ROADMAP.md`): `IExchangeAdapter` interface + shared domain models, `CoinDCXAdapter` (HMAC auth, balances/ticker/orderbook/OHLCV, order placement/cancel/status, WebSocket subscriptions), adapter factory/registry, integration tests against CoinDCX sandbox/fixtures. The credential-vault half of this phase's original scope is already done (this session).

## Database Status

**Implemented**: `users`, `roles`, `permissions`, `role_permissions`, `user_roles`, `oauth_accounts`, `refresh_tokens`, `email_verification_tokens`, `password_reset_tokens`, `user_settings`, `exchange_credentials`, `credential_audit_log`, `audit_log` — migrated via Alembic, exercised by the integration test suite against real PostgreSQL. Everything else in `DATABASE.md` (`accounts`, `strategies`, `orders`/`trades`/`positions`, `decisions`, `forecasts`, `advisory_opinions`, `notifications`, TimescaleDB hypertables) remains design-only. See `DATABASE.md` §3's note on `exchange_credentials.user_id` vs. the still-nonexistent `accounts` entity — a reconciliation Phase 2 must address.

## API Status

**Implemented** (`backend/app/api/v1/`): Auth, User Profile, Settings, Secure API Credential Vault, Admin foundation, Health/Readiness. See `API_REFERENCE.md` for the full endpoint table and `/api/docs` (OpenAPI) when the API is running for request/response schemas. Everything from Accounts & Exchange Credentials (Phase 2) onward remains planned.

## Deployment Status

`backend/Dockerfile` and root `docker-compose.yml` (api + postgres/timescaledb + redis) exist, following `DEPLOYMENT.md` §2's target design. **Not verified**: the Docker image build was attempted in this session's sandbox and blocked by the environment's network egress policy (no route to the Docker Hub registry CDN) — build and smoke-test in an environment with registry access before relying on it. CI pipeline (`.github/workflows/backend-ci.yml`) covers lint/type-check/test/dependency-scan/Docker-build but has not run on real GitHub Actions infrastructure yet. Production (Kubernetes/managed platform) remains untouched, per `ROADMAP.md` Phase 18.

## Testing Status

**Implemented**: `pytest` + `pytest-asyncio`, 65 tests, 80% line coverage on `backend/app`. Unit tests (`backend/tests/unit/`) cover password hashing/JWT, envelope encryption (including tamper-detection and key-rotation rewrap), password policy, and rate limiting without any infrastructure. Integration tests (`backend/tests/integration/`) run against a real ephemeral PostgreSQL database (`crypto_trader_test`) per `TESTING.md` §2, covering the full auth lifecycle (register/login/lockout/refresh-rotation/reuse-detection/logout/logout-everywhere/password-reset/email-verification), user profile, settings, credential vault (including cross-user isolation and plaintext-never-in-response checks), admin RBAC enforcement, and repository-layer edge cases. No frontend tests exist (no frontend code).

## Current Blockers

- **Docker build unverified**: this session's sandbox blocks network egress to the Docker Hub registry CDN, so `docker build` could not be completed end-to-end, only started (confirmed the daemon runs and the build reaches the image-pull step correctly). Needs a build+smoke-test pass in an environment with registry access before this is trusted.
- **No first-admin bootstrap path**: granting the `admin` role requires an existing admin (`admin:manage_roles` permission), so there is currently no way to create the first admin account except a direct DB operation. Should be resolved (e.g. an environment-gated bootstrap script) before any non-development deployment.
- **MFA not implemented**: required before `ROADMAP.md` Phase 12 (Live Trading); only schema columns exist today.

Open decisions carried forward from planning (tracked in `DECISIONS.md` "Open Questions"), plus one new one from this session:
- Background job framework: Celery vs Arq.
- Model registry approach for the Forecasting Engine.
- Exact signal-aggregation weighting formula for the Decision Pipeline.
- Frontend state-management library.
- Production container orchestration target.
- **New**: how `accounts` (Phase 2) reconciles with this phase's `user_id`-scoped `exchange_credentials` — see `DATABASE.md` §3.

## How to Resume

1. Read `CLAUDE.md`, then this file, then `TASKS.md`.
2. From `backend/`: `source .venv/bin/activate` (or recreate with `uv venv --python 3.12 .venv && uv pip install -e ".[dev]"`), ensure Postgres/Redis are reachable (`docker-compose up -d postgres redis` or local services), `alembic upgrade head`, then `pytest` to confirm a clean baseline before changing anything.
3. Before starting Phase 2 (Exchange Integration), resolve or consciously accept the "Current Blockers" above — especially the admin-bootstrap gap, since Phase 2's credential endpoints assume a working admin/trader RBAC split already works end-to-end.
4. Follow the git workflow in `CONTRIBUTING.md` / `CLAUDE.md` §7 for every subsequent change.
