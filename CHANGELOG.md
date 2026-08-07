# CHANGELOG.md

All notable changes to this project are recorded here, most recent first. Format loosely follows [Keep a Changelog](https://keepachangelog.com/); dates are in `YYYY-MM-DD`.

## [Unreleased]

### Added — 2026-08-07 (CoinDCX Integration & Real-Time Market Data Infrastructure)
- **Backend** (`backend/`, Python 3.11, FastAPI, SQLAlchemy 2.0 async): first application code in the repository.
  - Exchange abstraction (`app/exchanges/base.py::ExchangeProvider`, `ExchangeReadOnlyClient`, unimplemented/unwired `ExecutionInterface` stub) and registry.
  - `CoinDCXProvider`: REST client (public + HMAC-authenticated), request signing, response normalization, and a Socket.IO WebSocket manager with reconnect/backoff state machine. No order-placement capability exists anywhere.
  - `MockExchangeProvider` + `MockWebSocketFeed` for tests (simulates markets/ticker/candles/orderbook/trades/balances/failures/disconnects).
  - Core services: async HTTP client (retries/backoff/circuit breaker), token-bucket rate limiter, envelope-encryption credential vault, order-book state manager (snapshot/delta/staleness/gap detection), market-data service (ingestion + sampling + Redis caching), historical candle downloader (backfill/incremental/scheduled/manual, resumable), market-data freshness tracker, account-connectivity service, clock-skew monitor.
  - Database: SQLAlchemy models + Alembic migration `0001` — minimal `users`/`accounts`/`exchange_credentials` plus `markets`, `candles`, `ticker_snapshots`, `market_trades`, `order_book_snapshots`, `ingestion_status`, `connection_events`, `data_validation_failures` (TimescaleDB hypertables + retention policies, conditional on the extension being present).
  - API: minimal auth (`/auth/register`, `/auth/login`), exchange connection (`/exchange/connect|disconnect|verify|status`), account (`/account/info|balances`), market data (`/market/*`), health (`/health`, `/health/ready`).
  - `LIVE_TRADING_ENABLED` hard-clamped `False` in code, independent of configuration.
  - 115 tests (unit + integration), `ruff`/`mypy` clean.
- **Frontend** (`frontend/`, Next.js 14.2.35, TypeScript strict, Tailwind): login/register page, `/exchange` connection page (connect/disconnect/verify, status, sync, errors, market-data health — never re-displays a submitted secret), `/dashboard` read-only widgets (exchange/API/WebSocket/market-data/account-sync status, balances, connected markets). No trading controls. Verified end-to-end in a real browser against the real backend. 9 tests, lint/typecheck/build all pass.
- **Documentation:** `DECISIONS.md` ADR-009 through ADR-014 (CoinDCX documentation-access limitation and mitigation, minimal Phase-1-subset schema, dev/test auto-schema-creation, market-data sampling/retention policy, WebSocket full-snapshot strategy, Next.js version pin); updates to `PROJECT_CONTEXT.md`, `CLAUDE.md`, `ROADMAP.md`, `API_REFERENCE.md`, `DATABASE.md`, `SECURITY.md`, `TESTING.md`, `DEPLOYMENT.md`, `TASKS.md`.

### Notes
- **Starting state correction:** despite `ROADMAP.md` listing Phases 1–3 as prerequisites for this work, this session found **no application code existed at all** — only the Phase 0 planning suite. This session therefore built a minimal, deliberately-scoped subset of Phase 1 (Foundations) alongside the full Phase 2 (Exchange Integration) and Phase 3 (Market Data & Storage) — see `DECISIONS.md` ADR-011 for exactly what was and wasn't included, and why.
- CoinDCX's own documentation site was unreachable in this session's network environment; REST behavior was verified against CoinDCX's official documentation *source repository* on GitHub instead (reachable), while WebSocket channel/event names remain best-effort pending live doc access — see `DECISIONS.md` ADR-009.
- Next milestone: complete the remaining Phase 1 (Foundations) scope (CI/CD, docker-compose, RBAC/MFA) before Phase 4 (repo-numbering: Strategy Engine & Technical Indicators) — see `PROJECT_CONTEXT.md`.

### Added — 2026-08-07 (Phase 0 — Planning)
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
