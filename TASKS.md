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

## Phase 1 — Foundations (substantially complete)

- [x] Scaffold `backend/` folder structure per `CLAUDE.md` §6 (`frontend/` deferred to Phase 14)
- [x] Initialize backend Python project (`pyproject.toml`, Python 3.12, FastAPI/SQLAlchemy 2.0 async/Alembic)
- [ ] Initialize frontend TypeScript/Next.js project (Phase 14 — out of scope this session)
- [x] Set up `docker-compose.yml` (API, PostgreSQL+TimescaleDB, Redis — `frontend` service deferred to Phase 14)
- [x] Configure `pydantic-settings`-based config loading + `.env.example`
- [x] Set up structured logging (`structlog`, request-ID correlation)
- [x] Set up Alembic migrations tooling (initial migration generated and verified — `alembic check` reports no drift)
- [x] Create base DB schema: `users`, `roles`, `permissions`, `role_permissions`, `user_roles` (`accounts` deferred — see `DATABASE.md` §3)
- [x] Implement JWT auth (issuance, rotating/revocable refresh tokens, Argon2id password hashing)
- [x] Implement RBAC scaffolding (`admin`/`trader`/`viewer`, permission-based — see `DECISIONS.md` ADR-009)
- [x] Set up GitHub Actions CI (`.github/workflows/backend-ci.yml`: lint, type-check, test, dependency scan, Docker build) — not yet run on real GitHub Actions infra
- [ ] Add pre-commit hooks (`black`, `isort`, `ruff`, `eslint`, `prettier`) — not yet added, tracked in `SECURITY.md` §13
- [x] Write foundational unit/integration tests for auth (65 tests, 80% coverage)
- [x] Update `API_REFERENCE.md` with implemented auth endpoints
- [x] Update `DATABASE.md` with implemented schema
- [x] Update `CHANGELOG.md`

## Phase 2 — Exchange Integration Layer (credential vault done; adapter not started)

- [ ] Define `IExchangeAdapter` interface
- [ ] Define shared domain models (`Ticker`, `OrderBook`, `Candle`, `OrderRequest`, `OrderResult`, `AccountBalance`)
- [ ] Implement `CoinDCXAdapter`: HMAC auth
- [ ] Implement `CoinDCXAdapter`: balance/ticker/orderbook/OHLCV REST calls
- [ ] Implement `CoinDCXAdapter`: order placement/cancellation/status
- [ ] Implement `CoinDCXAdapter`: WebSocket market-data subscription + reconnection/backoff
- [ ] Implement `CoinDCXAdapter`: WebSocket account-update subscription
- [ ] Implement `ExchangeError` hierarchy + CoinDCX error-code mapping
- [ ] Implement adapter factory/registry
- [x] Implement encrypted storage/retrieval of exchange API credentials (`VaultService`, envelope encryption, versioning/rotation, per-credential audit trail — see `DECISIONS.md` ADR-011). Scoped to `SupportedExchange` (coindcx/binance/kraken/coinbase/bybit/okx) so adding an adapter later needs no vault changes.
- [ ] Integration tests against CoinDCX sandbox/testnet or recorded fixtures
- [ ] Reconcile `exchange_credentials.user_id` with the `accounts` entity this phase introduces (`DATABASE.md` §3 note)
- [x] Update `API_REFERENCE.md`, `DATABASE.md` (credential storage), `SECURITY.md` — done for the vault slice; revisit once the adapter ships
- [x] Update `CHANGELOG.md`

## Cross-Cutting: Authentication, User Management & Secure API Credential Vault (this session — COMPLETE)

Commissioned as one unit spanning the Phase 1 items above plus Phase 2's credential-vault item. Recorded here as its own entry since that's how the work was scoped and delivered, even though it maps onto `ROADMAP.md`'s existing phase numbers rather than introducing a new one.

- [x] User management: profile fields, account status lifecycle, soft delete, preferences (timezone/currency/theme)
- [x] Authentication: register/login/refresh/logout/logout-everywhere, password reset, email verification (architecture — real delivery is Phase 15), account lockout, rate limiting
- [x] RBAC: permission-based roles, admin foundation (role/permission management, user activation/suspension, audit review — API only, no dashboard)
- [x] Secure API Credential Vault: envelope encryption, versioning/rotation, audit logging, multi-exchange-ready
- [x] Settings module: notification/dashboard/trading/risk/AI/forecasting preference groups
- [x] Security: structured logging + request IDs, security headers, CORS, input validation, password policy, CSRF reserved (unwired), OAuth reserved (unwired)
- [x] Versioned REST API for all of the above
- [x] Tests: 65 tests, unit + integration, 80% coverage
- [x] Documentation: `CLAUDE.md`, `SECURITY.md`, `DATABASE.md`, `PROJECT_CONTEXT.md`, `CHANGELOG.md`, `API_REFERENCE.md`, `DECISIONS.md` (ADR-009–013), `TASKS.md` (this file) all updated
- [ ] **Not done, tracked as follow-ups** (see `SECURITY.md` §13 / `CLAUDE.md` §9): MFA, first-admin bootstrap, secrets-scanning in CI, verified Docker build, pre-commit hooks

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
