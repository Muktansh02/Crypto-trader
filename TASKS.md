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

## Strategy & Signal Intelligence Engine (standalone module — see `docs/strategy-engine.md`)

Built under a task-supplied "Phase 6" label that does not match this file's phase numbering (see note on Phase 4 below and `DECISIONS.md` ADR-009). Tracked here separately since it doesn't cleanly satisfy any single phase's acceptance criteria as written.

- [x] `IStrategy` interface, `ParameterSpec`/`StrategyConfig` (typed, versioned, in-memory), strategy registry
- [x] Causal indicator library (SMA/EMA/RSI/MACD/ATR/Bollinger/ADX/ROC/Momentum/VWAP) with explicit warm-up/`NOT_READY` handling
- [x] Look-ahead-safe feature pipeline + Data Quality Gate
- [x] Deterministic market-regime detector
- [x] 5 reference strategies (trend-following, momentum, mean-reversion, breakout, DCA)
- [x] Signal ensemble/aggregator (5 methods, conflict-safe, defaults to HOLD)
- [x] Signal filter chain (confidence/RR/liquidity/volatility/cooldown/dedup/regime/position)
- [x] Scope-limited no-look-ahead backtest runner + transaction costs + benchmarks + metrics
- [x] Static import-boundary safety guard + CRITICAL SAFETY TEST
- [x] Unauthenticated in-process API layer (strategies/signals/regimes/backtests)
- [x] 122 tests (unit/integration/security); `ruff`/`black`/`isort`/`mypy --strict` clean
- [ ] DB-backed strategy config persistence (needs Phase 1)
- [ ] Wiring to real exchange/market-data (needs Phases 2–3)
- [ ] Auth on the API layer (needs Phase 1)
- [ ] Full (vectorized + event-driven, job-persisted) Backtesting Engine (needs Phase 7 proper)
- [ ] Market Regime Visualization / Strategy Comparison / Signal Explorer frontend (needs Phase 14)

## Risk, Position Sizing & Capital Management Engine (standalone module — see `docs/risk-engine.md`)

Built under a task-supplied "Phase 9" label that does not match this file's phase numbering (this repo's Phase 5 is "Risk Engine"; see note on Phase 5 below and `DECISIONS.md` ADR-010). Tracked here separately since it doesn't cleanly satisfy Phase 5's acceptance criteria as written (no DB, no auth, no real Portfolio Service).

- [x] Versioned, validated `RiskConfiguration` with hard platform ceilings (no profile, including AGGRESSIVE, can exceed them) + `conservative`/`balanced`/`aggressive`/`default_safe` profiles
- [x] `RiskDecisionContext` built on the *existing* Strategy Engine `Signal`/`PositionState` models (no duplication)
- [x] Modular position-sizing engine: fixed-capital, fixed-%, risk-per-trade, ATR-based, volatility-/confidence-/liquidity-adjusted — safest candidate always wins
- [x] Thread-safe, atomic capital reservation ledger (`CapitalLedger.try_reserve`) — proven race-free with real threads
- [x] Full ordered risk pipeline (`RiskEngine.evaluate`): data quality gate, spot-only short protection, exposure/single-asset/correlated-group caps, position-count limits, liquidity/spread/slippage/volatility checks, circuit breakers, loss-streak/strategy-health gate, regime- and evidence-based multipliers, stop-loss/take-profit/risk-reward validation, order-frequency/cooldown/duplicate-signal protection, atomic sizing + reservation
- [x] Daily/weekly loss limits with timezone-aware reset boundary; account-level drawdown circuit breaker with manual-reset recovery policy
- [x] All nine circuit breaker types (`DAILY_LOSS`, `MAX_DRAWDOWN`, `RAPID_LOSS`, `ABNORMAL_VOLATILITY`, `ABNORMAL_SPREAD`, `MARKET_DATA_FAILURE`, `EXECUTION_FAILURE`, `REPEATED_STRATEGY_LOSS`, `SYSTEM_HEALTH`); emergency stop; server-side kill switch (env-forceable, default off)
- [x] In-memory, append-only, bounded `RiskEventLog` (decisions, breaker trips, emergency-stop toggles, config version changes) — Rejected Trade Explorer / Risk Rule Inspector data source
- [x] Static import-boundary safety guard (reuses the Strategy Engine's scanner) + credential-field blocklist + structural "never increases risk" guarantee on `RiskDecision`
- [x] Unauthenticated in-process API layer (config/profile, evaluate, exposure, circuit breakers, emergency stop, kill switch, equity/exit bookkeeping hooks, audit-log endpoints)
- [x] Backtest integration: every BUY/SELL signal from the existing Strategy Engine backtest runner can be risk-gated end to end
- [x] 124 new tests (unit/integration/security), incl. real-thread concurrency tests and the CRITICAL tests named in the task spec (capital safety, drawdown, daily loss, stop-loss-required, live-safety); `ruff`/`black`/`isort`/`mypy --strict` clean — 246 tests total across both standalone engines
- [ ] DB-backed `RiskConfiguration`/audit-log persistence (needs Phase 1)
- [ ] Auth on the API layer (needs Phase 1)
- [ ] Real Portfolio Service for exposure/PnL instead of the risk-owned `RiskEngineState` bookkeeping stand-in (needs Phase 13)
- [ ] Wiring to the real Execution Engine so approved decisions actually become orders (needs Phase 6)
- [ ] Real order-book/liquidity/correlation data feed (needs Phases 2–3)
- [ ] Risk Dashboard / Risk Rule Inspector / Rejected Trade Explorer frontend (needs Phase 14)
- [ ] Continuously-monitored trailing-stop updater tied to live price ticks (needs Phases 6/11)

## Phase 1 — Foundations (not started)

- [ ] Scaffold `backend/` and `frontend/` folder structure per `CLAUDE.md` §6
- [ ] Initialize backend Python project (dependency management, `pyproject.toml`)
- [ ] Initialize frontend TypeScript/Next.js project
- [ ] Set up `docker-compose.yml` (API, frontend, PostgreSQL+TimescaleDB, Redis)
- [ ] Configure `pydantic-settings`-based config loading + `.env.example`
- [ ] Set up structured logging (`structlog` or equivalent)
- [ ] Set up Alembic migrations tooling
- [ ] Create base DB schema: `users`, `accounts`, `roles`
- [ ] Implement JWT auth (issuance, refresh, password hashing)
- [ ] Implement RBAC scaffolding (`admin`/`trader`/`viewer`)
- [ ] Set up GitHub Actions CI (lint, type-check, unit tests, build)
- [ ] Add pre-commit hooks (`black`, `isort`, `ruff`, `eslint`, `prettier`)
- [ ] Write foundational unit/integration tests for auth
- [ ] Update `API_REFERENCE.md` with implemented auth endpoints
- [ ] Update `DATABASE.md` with implemented schema
- [ ] Update `CHANGELOG.md`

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

## Phase 4 — Strategy Engine & Technical Indicators (blocked on Phases 1–3; logic largely prototyped standalone)

Note: the "Strategy & Signal Intelligence Engine" section above already implements the `IStrategy` interface, indicator library, and 5 reference strategies (more than the 2 required here) as a standalone module with in-memory config. This phase is still "not started" in the sense that matters for `ROADMAP.md` acceptance criteria — DB-backed persistence and real market-data wiring — but the core logic does not need to be rewritten, only integrated, when Phases 1–3 land.

- [x] Define `IStrategy` interface and `StrategySignal` (`Signal`) model — done standalone, see above
- [x] Indicator library: SMA/EMA, RSI, MACD, Bollinger Bands, ATR, volume indicators — done standalone, see above
- [ ] Per-timeframe indicator caching (not implemented — each `compute_features` call recomputes)
- [x] Reference strategy #1 (trend-following) — done standalone
- [x] Reference strategy #2 (mean-reversion) — done standalone (plus momentum, breakout, DCA)
- [ ] Strategy configuration storage (DB-backed, versioned) — needs Phase 1
- [x] Tests against known fixture windows — done standalone (122 tests)
- [x] Update `DATABASE.md`, `API_REFERENCE.md`, `CHANGELOG.md` — status notes added; full "Implemented" marking still needs the DB-backed version

## Phase 5 — Risk Engine (blocked on Phases 1, 6, 13; logic largely prototyped standalone)

Note: the "Risk, Position Sizing & Capital Management Engine" section above already implements position sizing, exposure caps, circuit breakers, kill switch, and per-decision risk limits as a standalone module with in-memory config. This phase is still "not started" in the sense that matters for `ROADMAP.md` acceptance criteria — DB-backed config, auth, real Portfolio Service, and Execution Engine wiring — but the core logic does not need to be rewritten, only integrated, when Phases 1/6/13 land.

- [x] Position sizing: fixed-fractional (fixed-capital/fixed-% methods) — done standalone, see above
- [x] Position sizing: volatility-adjusted (plus ATR-based, confidence-adjusted, liquidity-adjusted — exceeds the 2 required) — done standalone, see above
- [x] Exposure caps: per-asset, per-strategy, portfolio-level (plus correlated-group) — done standalone, see above
- [x] Max daily loss / drawdown circuit breaker — done standalone, see above; **auto-flatten not implemented** (needs Execution Engine, Phase 6, to actually close positions — the breaker halts *new* entries today)
- [x] Stop-loss / take-profit enforcement (validation at decision time) — done standalone, see above
- [ ] Trailing-stop management (continuous monitoring tied to live price ticks — needs Phases 6/11)
- [x] Manual kill switch — done standalone, see above
- [x] Automatic kill switch triggers (drawdown/daily-loss circuit breakers feed into the same reject path) — done standalone; exchange-connectivity-loss/reconciliation-drift triggers need Phase 2/13
- [ ] Per-mode risk limit configuration (Demo/Forward-Test/Live) — profiles exist (CONSERVATIVE/BALANCED/AGGRESSIVE) but not yet mode-scoped; needs Phase 1 config storage
- [x] Unit tests per risk rule — done standalone (123 tests), see above
- [x] Integration test: kill switch blocks all order placement — done standalone against the Risk Engine gate (`tests/integration/test_risk_pipeline.py`); needs re-verification against the real Execution Engine once Phase 6 exists
- [x] Update `RISK_ENGINE.md`, `CHANGELOG.md` — status notes added; full "Implemented" marking still needs the DB-backed version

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
