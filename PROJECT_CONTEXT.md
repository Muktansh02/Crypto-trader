# PROJECT_CONTEXT.md — Current Snapshot

This file is a living status snapshot. Update it at the end of every work session so the next session (Claude or human) can resume without re-deriving context. For narrative history of decisions, see `DECISIONS.md`; for the phase plan, see `ROADMAP.md`; for granular tasks, see `TASKS.md`.

**Last updated:** 2026-08-07
**Updated by:** CoinDCX integration & market-data infrastructure session (Claude)

---

## Current Architecture

Full detail in `ARCHITECTURE.md`. Summary: Python/FastAPI backend, React/Next.js/TypeScript frontend, PostgreSQL + TimescaleDB, Redis. Exchange-agnostic core via an `IExchangeAdapter`-equivalent (`app/exchanges/base.py::ExchangeProvider`) interface, with CoinDCX as the first implementation and a `MockExchangeProvider` for tests. Trade decisions / Risk Engine / Decision Pipeline do not exist yet (later phases) — this session's scope is exchange connectivity and market-data infrastructure only, explicitly **not** trading logic.

## Completed Work (this session)

Starting state: only Phase 0 (planning docs) existed — **no application code at all**, despite `ROADMAP.md` implying Phases 1-3 might already be done. This session built, from nothing:

**Backend (`backend/`, Python 3.11, FastAPI, SQLAlchemy 2.0 async):**
- `app/core/`: `pydantic-settings` config (incl. hard-clamped `live_trading_enabled` — see `DECISIONS.md` on the `LIVE_TRADING_ENABLED` flag), `structlog` structured logging, JWT + Argon2 password hashing + Fernet envelope-encryption primitives.
- `app/domain/`: canonical models (`Market`, `Ticker`, `Candle`, `Trade`, `OrderBook`, `OrderBookLevel`, `ExchangeBalance`, `ExchangeAccount`, `ExchangeConnectionStatus`, `StreamHealth`) and a typed exchange-error hierarchy.
- `app/exchanges/`: `ExchangeProvider` Protocol (read-only, no order-placement method exists), `ExchangeReadOnlyClient` safety-boundary wrapper, unimplemented/unwired `ExecutionInterface` stub, adapter registry/factory.
  - `coindcx/`: REST client (public + HMAC-authenticated), request signing (`auth.py`), response normalization (`normalize.py`), `CoinDCXProvider`, Socket.IO WebSocket manager with reconnect/backoff state machine (`websocket.py`), and `constants.py` isolating every doc-derived value (see `DECISIONS.md` ADR-009 for the documentation-access story).
  - `mock/`: `MockExchangeProvider` + `MockWebSocketFeed` simulating markets/ticker/candles/orderbook/trades/balances/failures for tests.
- `app/services/`: async HTTP client (retries, backoff, circuit breaker), token-bucket rate limiter, credential vault (envelope encryption), order-book state manager (snapshot/delta/staleness/gap detection), market-data service (ingestion + sampling + Redis caching), historical candle downloader (resumable/deduped/batched, backfill/incremental/scheduled/manual modes), market-health/freshness tracker, account-connectivity service, clock-skew monitor.
- `app/db/`: SQLAlchemy models (`users`, `accounts`, `exchange_credentials`, `markets`, `candles`, `ticker_snapshots`, `market_trades`, `order_book_snapshots`, `ingestion_status`, `connection_events`, `data_validation_failures`) + Alembic migration `0001` (incl. conditional TimescaleDB hypertable/retention-policy setup) + a repository layer.
- `app/api/v1/`: minimal auth (`/auth/register`, `/auth/login`), exchange connection (`/exchange/connect|disconnect|verify|status`), account (`/account/info|balances`), market data (`/market/symbols|ticker|orderbook|trades|candles`), health (`/health`, `/health/ready`). **No order-placement endpoint exists anywhere.**
- `backend/tests/`: 115 tests (unit + integration), all passing; `ruff` and `mypy` clean.

**Frontend (`frontend/`, Next.js 14.2.35, TypeScript strict, Tailwind):**
- `/` — login/register.
- `/exchange` — connection page: connect/disconnect/verify, connection status, last sync, last error, market-data health. Never displays a submitted API key/secret again (only a masked hint).
- `/dashboard` — read-only widgets: Exchange/API/WebSocket/Market-Data/Account-Sync status, last sync, available/locked balance, connected markets. No trading controls anywhere.
- Verified end-to-end in a real browser against the real backend (screenshots taken during this session); `npm run build`, `npm run lint`, `tsc --noEmit`, and `vitest run` all pass.

**Docs:** this file, `CLAUDE.md`, `DECISIONS.md` (5 new ADRs, 009–013, plus 014 for the Next.js version pin), `TASKS.md`, `CHANGELOG.md`, `API_REFERENCE.md`, `DATABASE.md`, `SECURITY.md`, `TESTING.md`, `DEPLOYMENT.md`, `ARCHITECTURE.md`.

## Explicitly NOT Done

- **No order placement, cancellation, or fund movement anywhere.** `ExchangeProvider` has no such method; `ExecutionInterface` is unimplemented and unwired; `LIVE_TRADING_ENABLED` is hard-clamped `False` in code (`app/core/config.py::Settings.live_trading_enabled`), not just config.
- Strategy Engine, Risk Engine, Decision Pipeline, Execution Engine, Backtesting, Forecasting, AI Advisory — none started (later `ROADMAP.md` phases).
- RBAC, MFA, refresh-token rotation/revocation — only a minimal register/login exists (`DECISIONS.md` ADR-011).
- CI/CD pipeline, docker-compose dev environment, pre-commit hooks — remaining Phase 1 (Foundations) scope.
- CoinDCX WebSocket channel/event names are best-effort, not doc-verified (`DECISIONS.md` ADR-009/ADR-013) — official docs were unreachable in this session's network environment.

## Next Milestone

Two legitimate next steps, depending on priority:
1. **Finish Phase 1 — Foundations** (CI/CD, docker-compose, RBAC/MFA, pre-commit hooks) — the honest prerequisite `ROADMAP.md` already specifies, now overdue.
2. **Phase 4 (repo-numbering) — Strategy Engine & Technical Indicators**, which can now build on a real Market Data Service instead of nothing.

`ROADMAP.md`'s own dependency ordering says (1) before (2); confirm with the user before choosing which to start.

## Database Status

Alembic migration `0001` exists and creates the full schema described above (see `DATABASE.md`). Verified against sqlite (tests) and designed for Postgres+TimescaleDB (hypertable/retention-policy statements are conditional on the extension being present). Not yet run against a real Postgres+TimescaleDB instance in this session (no such instance was available in the sandbox) — do that before relying on it in a real environment.

## API Status

Implemented and documented in `API_REFERENCE.md`: `/auth/*`, `/exchange/*`, `/account/*`, `/market/*`, `/health*`. All endpoints except `/auth/*` and `/health*` require a Bearer JWT. No order-management endpoints exist.

## Deployment Status

Still **not provisioned** — no docker-compose, no CI. Local dev requires manual `python -m venv` + `pip install -r backend/requirements-dev.txt` and `npm install` in `frontend/` (see `DEPLOYMENT.md` for the exact commands verified this session).

## Testing Status

Backend: 115 tests (`pytest`), all passing; `ruff check` and `mypy` clean. Frontend: 9 tests (`vitest`), `next lint`, `tsc --noEmit`, and `next build` all pass. See `TESTING.md` for exact commands.

## Current Blockers

- CoinDCX WebSocket documentation was unreachable in this session (network egress policy) — the WebSocket implementation is best-effort pending verification (`DECISIONS.md` ADR-009).
- No Postgres+TimescaleDB instance was available in this sandbox to validate migration `0001` against a real hypertable setup.
- Carried over from Phase 0: background job framework (Celery vs Arq), model registry approach, signal-aggregation formula, frontend state-management library, production container orchestration target — all still open, see `DECISIONS.md` "Open Questions".

## How to Resume

1. Read `CLAUDE.md`, then this file, then `TASKS.md`.
2. `cd backend && python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements-dev.txt` then `pytest -q` to confirm the suite still passes.
3. `cd frontend && npm install && npm run build` to confirm the frontend still builds.
4. Confirm scope with the user before starting the next phase — see "Next Milestone" above.
