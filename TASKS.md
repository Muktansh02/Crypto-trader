# TASKS.md — Task Tracker

Granular, checkbox-level task list. This file is expected to change often — update it every session. High-level phase context lives in `ROADMAP.md`; this file is the working list underneath it.

Conventions: `[ ]` not started, `[~]` in progress, `[x]` done. Group tasks under their `ROADMAP.md` phase.

---

## Phase 0 — Planning & Architecture

- [x] Write `CLAUDE.md`
- [x] Write `PROJECT_CONTEXT.md`
- [x] Write `ARCHITECTURE.md`
- [x] Write `TASKS.md` (this file)
- [x] Write `CHANGELOG.md`
- [x] Write `README.md`
- [x] Write `DECISIONS.md`
- [x] Write `ROADMAP.md`
- [x] Write `SECURITY.md`
- [x] Write `RISK_ENGINE.md`
- [x] Write `API_REFERENCE.md`
- [x] Write `DATABASE.md`
- [x] Write `DEPLOYMENT.md`
- [x] Write `TESTING.md`
- [x] Write `CONTRIBUTING.md`
- [x] Commit full documentation suite

## Phase 1 — Foundations (PARTIAL — minimal subset done, see `DECISIONS.md` ADR-011)

- [x] Scaffold `backend/` and `frontend/` folder structure per `CLAUDE.md` §6 (subset actually needed so far)
- [x] Initialize backend Python project (`backend/pyproject.toml`, `requirements.txt`/`requirements-dev.txt`)
- [x] Initialize frontend TypeScript/Next.js project
- [ ] Set up `docker-compose.yml` (API, frontend, PostgreSQL+TimescaleDB, Redis)
- [x] Configure `pydantic-settings`-based config loading + `.env.example` (backend and frontend)
- [x] Set up structured logging (`structlog`)
- [x] Set up Alembic migrations tooling
- [x] Create base DB schema: `users`, `accounts` — **no `roles`/`user_roles` table yet**
- [~] Implement JWT auth: issuance done (`/auth/register`, `/auth/login`); refresh-token *consumption* endpoint not implemented; password hashing (Argon2) done
- [ ] Implement RBAC scaffolding (`admin`/`trader`/`viewer`)
- [ ] Set up GitHub Actions CI (lint, type-check, unit tests, build)
- [ ] Add pre-commit hooks (`black`, `isort`, `ruff`, `eslint`, `prettier`)
- [x] Write foundational unit/integration tests for auth (`tests/integration/test_api_auth_and_exchange.py`)
- [x] Update `API_REFERENCE.md` with implemented auth endpoints
- [x] Update `DATABASE.md` with implemented schema
- [x] Update `CHANGELOG.md`

## Phase 2 — Exchange Integration Layer ✅ DONE (this session)

- [x] Define `ExchangeProvider` interface (`app/exchanges/base.py`) — this repo's name for `IExchangeAdapter`
- [x] Define shared domain models (`Ticker`, `OrderBook`, `Candle`, `Market`, `Trade`, `ExchangeAccount`, `ExchangeBalance`, `ExchangeConnectionStatus`) — **deliberately no `OrderRequest`/`OrderResult`**, no execution capability exists
- [x] Implement `CoinDCXProvider`: HMAC auth (`app/exchanges/coindcx/auth.py`)
- [x] Implement `CoinDCXProvider`: balance/ticker/orderbook/OHLCV REST calls
- [ ] ~~Implement `CoinDCXProvider`: order placement/cancellation/status~~ — **explicitly out of scope**, no such method exists on `ExchangeProvider`
- [x] Implement `CoinDCXProvider`: WebSocket market-data subscription + reconnection/backoff (`app/exchanges/coindcx/websocket.py`) — channel/event names are best-effort, see `DECISIONS.md` ADR-009
- [ ] ~~Implement `CoinDCXProvider`: WebSocket account-update subscription~~ — not documented/confirmed anywhere reachable; not implemented
- [x] Implement `ExchangeError` hierarchy + CoinDCX error-code mapping
- [x] Implement adapter factory/registry (`app/exchanges/registry.py`)
- [x] Implement encrypted storage/retrieval of exchange API credentials (`app/services/credential_vault.py`, envelope encryption)
- [x] Integration tests: `respx`-mocked HTTP (no CoinDCX sandbox was reachable in this environment) — `tests/integration/test_coindcx_provider.py`, `test_mock_provider.py`
- [x] Update `API_REFERENCE.md`, `DATABASE.md` (credential storage), `SECURITY.md`
- [x] Update `CHANGELOG.md`

## Phase 3 — Market Data & Storage ✅ DONE (this session)

- [x] Market Data Service: live ingestion + normalization (`app/services/market_data_service.py`)
- [x] TimescaleDB hypertables for OHLCV/tick data (migration `0001`, conditional on extension presence — not verified against a real Postgres+TimescaleDB instance, none available in the session sandbox)
- [x] Historical OHLCV backfill job (`app/services/historical_downloader.py`) — backfill/incremental/scheduled/manual, resumable, deduped
- [x] Redis caching for hot ticker/orderbook snapshots (`app/services/cache.py`, fails soft)
- [x] Retention policies (90d trades, 30d ticker/orderbook snapshots, 180d connection events) — **no continuous aggregates yet** (not needed until a consumer requires multi-timeframe rollups)
- [x] Tests: ingestion correctness, backfill resumability/dedup (`tests/integration/test_market_data_service.py`, `test_historical_downloader.py`) — **query performance not benchmarked** (no real Postgres+TimescaleDB instance available)
- [x] Update `DATABASE.md`, `CHANGELOG.md`

### Additional (beyond this repo's own Phase 2/3 scope, done because the external task spec required them)

- [x] Reusable async HTTP client with retries/backoff/circuit breaker (`app/services/http_client.py`, `circuit_breaker.py`)
- [x] Central rate-limit manager (`app/services/rate_limiter.py`)
- [x] Order-book state manager: snapshot/delta/staleness/sequence-gap/duplicate detection (`app/services/orderbook_manager.py`)
- [x] Market-data freshness/health tracker (`app/services/market_health.py`)
- [x] `MockExchangeProvider` + `MockWebSocketFeed` (`app/exchanges/mock/`)
- [x] Minimal read-only FastAPI app (auth, exchange connection, account, market data, health endpoints)
- [x] Minimal Next.js frontend: connection page + dashboard widgets, verified end-to-end in a real browser
- [x] 115 backend tests + 9 frontend tests, `ruff`/`mypy`/`eslint`/`tsc` clean

## Phase 4 — Strategy Engine & Technical Indicators (not started)

- [ ] Define `IStrategy` interface and `StrategySignal` model
- [ ] Indicator library: SMA/EMA, RSI, MACD, Bollinger Bands, ATR, volume indicators
- [ ] Per-timeframe indicator caching
- [ ] Reference strategy #1 (trend-following)
- [ ] Reference strategy #2 (mean-reversion)
- [ ] Strategy configuration storage (DB-backed, versioned)
- [ ] Tests against known fixture windows
- [ ] Update `DATABASE.md`, `API_REFERENCE.md`, `CHANGELOG.md`

## Phase 5 — Risk Engine (not started)

- [ ] Position sizing: fixed-fractional
- [ ] Position sizing: volatility-adjusted
- [ ] Exposure caps: per-asset, per-strategy, portfolio-level
- [ ] Max daily loss / drawdown circuit breaker + auto-flatten
- [ ] Stop-loss / take-profit enforcement
- [ ] Trailing-stop management
- [ ] Manual kill switch
- [ ] Automatic kill switch triggers
- [ ] Per-mode risk limit configuration (Demo/Forward-Test/Live)
- [ ] Unit tests per risk rule
- [ ] Integration test: kill switch blocks all order placement
- [ ] Update `RISK_ENGINE.md`, `CHANGELOG.md`

## Phase 6 — Execution Engine & Demo Trading (not started)

- [ ] OMS: idempotent order submission (client order IDs)
- [ ] OMS: retry/backoff on transient errors
- [ ] OMS: reconciliation loop
- [ ] `SimulatedExecutionAdapter`
- [ ] Wire Demo mode end-to-end (Strategy → Risk → Execution(sim) → Portfolio)
- [ ] Tests: simulated fills, partials, cancellations
- [ ] Update `API_REFERENCE.md`, `CHANGELOG.md`

## Phase 7 — Backtesting Engine (not started)

- [ ] Vectorized backtest mode
- [ ] Event-driven backtest mode
- [ ] No-look-ahead-bias enforcement (simulation-clock windowing)
- [ ] Backtest job runner + result persistence
- [ ] Reuse Analytics report format
- [ ] Regression tests against known reference strategy/window
- [ ] Update `TESTING.md`, `CHANGELOG.md`

## Phase 8 — Forecasting Models (not started)

- [ ] Define `ForecastingService` interface
- [ ] Decide + document model registry approach (`DECISIONS.md`)
- [ ] Train/integrate baseline forecasting model (offline)
- [ ] Production inference wiring (versioned artifact loading)
- [ ] Latency/perf validation
- [ ] Update `ARCHITECTURE.md` if implementation deviates, `CHANGELOG.md`

## Phase 9 — AI Advisory Layer (Claude Integration) (not started)

- [ ] Define `AdvisoryOpinion` schema
- [ ] Structured prompt design for market-context summarization
- [ ] Async Claude API client with timeout + caching + rate limiting
- [ ] Per-strategy `advisory_enabled` / `advisory_weight` config
- [ ] Prompt/response audit logging (secrets/PII excluded)
- [ ] Tests: pipeline functions correctly with Advisory disabled; simulated timeout doesn't block trading
- [ ] Update `ARCHITECTURE.md` §9.4 if implementation deviates, `CHANGELOG.md`

## Phase 10 — Decision Pipeline (not started)

- [ ] Signal Aggregator implementation (weighting scheme per `DECISIONS.md`)
- [ ] `TradeDecision` model
- [ ] Immutable Decision Audit Log persistence
- [ ] Full wiring: Strategy + Forecasting + Advisory + Risk → Decision
- [ ] Tests: full audit reconstructability
- [ ] Update `DATABASE.md`, `API_REFERENCE.md`, `CHANGELOG.md`

## Phase 11 — Forward Testing (not started)

- [ ] Forward-Test Runner (scheduler-driven)
- [ ] Promotion policy engine (duration + performance + risk compliance)
- [ ] Dashboard/API visibility into promotion status
- [ ] Tests: promotion gating correctness
- [ ] Update `RISK_ENGINE.md`, `CHANGELOG.md`

## Phase 12 — Live Trading Enablement (not started)

- [ ] `LiveExecutionAdapter`
- [ ] Mandatory MFA + explicit Live opt-in flow
- [ ] Live-only risk defaults + prominent kill switch in UI
- [ ] Real-time alerting on every Live order
- [ ] Staged test: kill switch halts Live trading within one polling cycle
- [ ] Update `SECURITY.md`, `RISK_ENGINE.md`, `CHANGELOG.md`

## Phase 13 — Portfolio Management & Analytics (not started)

- [ ] Portfolio Service: positions, balances, PnL, equity curve
- [ ] Exchange reconciliation job
- [ ] Analytics Service: Sharpe/Sortino/drawdown/win-rate/profit-factor/exposure-time
- [ ] Shared analytics code path across Backtest/Forward-Test/Live
- [ ] Update `DATABASE.md`, `API_REFERENCE.md`, `CHANGELOG.md`

## Phase 14 — Frontend Dashboard (not started)

- [ ] Auth flows (login, MFA)
- [ ] Live/Demo blotter
- [ ] Portfolio & PnL views
- [ ] Strategy lifecycle management UI
- [ ] Backtest runner UI
- [ ] Risk configuration & circuit-breaker status UI
- [ ] Decision Audit explorer
- [ ] Alerts center
- [ ] Update `README.md`, `CHANGELOG.md`

## Phase 15 — Notifications & Alerting (not started)

- [ ] Notification Service (email + webhook)
- [ ] Event triggers from Execution/Risk/system health
- [ ] SLA validation tests
- [ ] Update `ARCHITECTURE.md`, `CHANGELOG.md`

## Phase 16 — Observability (not started)

- [ ] Prometheus metrics export
- [ ] Grafana dashboards
- [ ] Structured log aggregation
- [ ] Error tracking integration
- [ ] Health/readiness probes
- [ ] Update `DEPLOYMENT.md`, `CHANGELOG.md`

## Phase 17 — Security Hardening & Audit (not started)

- [ ] Dependency vulnerability scanning in CI
- [ ] Secrets-scanning in CI
- [ ] Penetration test on auth + order-placement paths
- [ ] Review encryption-at-rest for exchange credentials
- [ ] Update `SECURITY.md`, `CHANGELOG.md`

## Phase 18 — Production Deployment (not started)

- [ ] Kubernetes manifests / managed platform config
- [ ] Managed PostgreSQL/Timescale + Redis provisioning
- [ ] CI/CD promotion pipeline (staging → production)
- [ ] Rollback procedure documented + tested
- [ ] Backup/restore drill
- [ ] Update `DEPLOYMENT.md`, `CHANGELOG.md`

## Phase 19 — Documentation Finalization & Handover (not started)

- [ ] Full reconciliation pass over all 15 root docs
- [ ] Complete `API_REFERENCE.md`
- [ ] Verify `DEPLOYMENT.md` runbooks against real production steps
- [ ] Final `CHANGELOG.md` entry for v1.0

---

## Backlog / Unscheduled Ideas

- [ ] Multi-exchange: second adapter (e.g., Binance) to prove out the abstraction end-to-end
- [ ] Mobile-responsive dashboard pass
- [ ] Exportable PDF/CSV analytics reports
- [ ] Webhook-based third-party strategy signal ingestion
- [ ] Multi-tenant account support beyond single-operator use

## Carried-over from Phase 2/3 session (not blocking, but should not be forgotten)

- [ ] Verify CoinDCX WebSocket channel/event names (`app/exchanges/coindcx/constants.py`) against live `docs.coindcx.com` the moment it's reachable — current values are best-effort (`DECISIONS.md` ADR-009); switch `OrderBookStateManager` from always-snapshot to real incremental deltas once the protocol is confirmed (ADR-013).
- [ ] Run Alembic migration `0001` against a real PostgreSQL + TimescaleDB instance and verify hypertable/retention-policy creation (only sqlite was available in the session sandbox).
- [ ] Upgrade frontend to Next.js 16.x + React 19 to close the remaining `npm audit` advisories (`DECISIONS.md` ADR-014) — verify App Router pages still work after the bump.
- [ ] Complete remaining Phase 1 (Foundations) scope: docker-compose dev environment, CI pipeline, RBAC (`admin`/`trader`/`viewer`), MFA, refresh-token rotation/revocation, pre-commit hooks.
- [ ] Wire a `/api/v1/ws` multiplexed WebSocket gateway so the frontend can subscribe to live ticks/order-book updates directly, instead of only REST-polling `/market/*` (the backend's internal CoinDCX WebSocket manager and `MarketDataService` already exist — only the frontend-facing broadcast layer is missing).
