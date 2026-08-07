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

## Phase 1 — Foundations

### Stage A — Project Scaffold ✅ COMPLETE

- [x] Scaffold `backend/` and `frontend/` folder structure per `CLAUDE.md` §6
- [x] Initialize backend Python project (`uv` + `pyproject.toml`, see `DECISIONS.md` ADR-011/ADR-012)
- [x] Initialize frontend TypeScript/Next.js project (App Router, Tailwind, ESLint, Prettier, absolute imports via `@/*`)
- [x] Set up `docker-compose.yml` (API, frontend, PostgreSQL+TimescaleDB, Redis) + `docker-compose.prod.yml` overlay
- [x] Write multi-stage `development`/`production` Dockerfiles for backend and frontend (`infra/docker/`)
- [x] Configure `pydantic-settings`-based config loading + `.env.example` (backend and frontend)
- [x] Set up structured logging (`structlog`), daily-rotating file handlers, request logging middleware
- [x] Global exception handlers + standard `APIResponse`/`APIError` response envelope (`DECISIONS.md` ADR-010)
- [x] Set up Alembic migrations tooling (env.py reads `Settings.database_url`; zero revisions — no tables yet by design)
- [x] Async SQLAlchemy engine/session management + generic `BaseRepository` (no concrete repositories — no models yet)
- [x] `/api/v1/health` (liveness) and `/api/v1/health/ready` (DB + Redis readiness) endpoints, Swagger/ReDoc/OpenAPI wired
- [x] Set up GitHub Actions CI (`.github/workflows/ci.yml`: lint, type-check, unit tests + coverage, frontend build, Docker build + compose validation)
- [x] Add pre-commit hooks (`black`, `isort`, `ruff`, `eslint`, `prettier`) — `.pre-commit-config.yaml`
- [x] Configure `pytest` (backend) and `Vitest` + React Testing Library (frontend) with coverage reporting
- [x] Write scaffold-verification tests (health endpoints, `cn` utility)
- [x] Update `CHANGELOG.md`, `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ROADMAP.md`, `DECISIONS.md`, `DATABASE.md`, `TESTING.md`, `DEPLOYMENT.md`, `API_REFERENCE.md`

### Stage B — Authentication & Base Schema (not started, next up)

- [ ] Create base DB schema: `users`, `roles`/`user_roles`, `accounts` (first Alembic migration)
- [ ] Implement JWT auth (issuance, refresh, password hashing)
- [ ] Implement RBAC scaffolding (`admin`/`trader`/`viewer`)
- [ ] Write foundational unit/integration tests for auth (against real Postgres via `docker-compose`, using the `integration` pytest marker)
- [ ] Update `API_REFERENCE.md` §2 (Auth) from Planned to Implemented
- [ ] Update `DATABASE.md` with implemented schema + migration history
- [ ] Update `CHANGELOG.md`, `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ROADMAP.md`

## Phase 2 — Exchange Integration Layer (not started)

- [ ] Define `IExchangeAdapter` interface
- [ ] Define shared domain models (`Ticker`, `OrderBook`, `Candle`, `OrderRequest`, `OrderResult`, `AccountBalance`)
- [ ] Implement `CoinDCXAdapter`: HMAC auth
- [ ] Implement `CoinDCXAdapter`: balance/ticker/orderbook/OHLCV REST calls
- [ ] Implement `CoinDCXAdapter`: order placement/cancellation/status
- [ ] Implement `CoinDCXAdapter`: WebSocket market-data subscription + reconnection/backoff
- [ ] Implement `CoinDCXAdapter`: WebSocket account-update subscription
- [ ] Implement `ExchangeError` hierarchy + CoinDCX error-code mapping
- [ ] Implement adapter factory/registry
- [ ] Implement encrypted storage/retrieval of exchange API credentials
- [ ] Integration tests against CoinDCX sandbox/testnet or recorded fixtures
- [ ] Update `API_REFERENCE.md`, `DATABASE.md` (credential storage), `SECURITY.md` if needed
- [ ] Update `CHANGELOG.md`

## Phase 3 — Market Data & Storage (not started)

- [ ] Market Data Service: live ingestion + normalization
- [ ] TimescaleDB hypertables for OHLCV/tick data
- [ ] Historical OHLCV backfill job
- [ ] Redis caching for hot ticker/orderbook snapshots
- [ ] Retention + continuous-aggregate policies
- [ ] Tests: ingestion correctness, backfill completeness, query performance
- [ ] Update `DATABASE.md`, `CHANGELOG.md`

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
