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

## AI Advisory / LLM Market Intelligence Engine (standalone module — see `docs/llm-architecture.md`)

Built under a task-supplied "Phase 8" label that does not match this file's phase numbering (see note on Phase 9 below and `DECISIONS.md` ADR-010). Tracked here separately since it doesn't cleanly satisfy any single phase's acceptance criteria as written.

- [x] `DecisionEvidence` standardized evidence packet (reuses real Strategy Engine `Signal`/`MarketRegime`; documented placeholders for forecast/portfolio/risk) + per-item freshness/staleness tracking
- [x] `LLMProvider` abstraction: `OpenRouterProvider` (isolated, key-safe) + offline `MockLLMProvider` (default when no API key configured) + optional `FallbackProvider`
- [x] Configurable `FAST_MODEL`/`DEEP_MODEL` routing by `AnalysisMode` — no model name hardcoded outside config (`docs/llm-model-selection.md`)
- [x] Versioned prompts (`decision-analysis-v1`, `post-trade-analysis-v1`) — system/evidence/task/schema separation, explicit prompt-injection defense, hallucination defense (`UNKNOWN` over invention)
- [x] Strict JSON Schema + `LLMRawDecision`/`LLMDecisionContext` validation: schema/enum, NaN/Infinity rejection, numeric-sanity zone checks, `extra="forbid"`
- [x] `DecisionCache` (fingerprint/TTL), `RateLimiterGroup` (per-minute/hour/concurrency), `BudgetGuard` (daily/monthly/per-request), cost/token estimation
- [x] `TriggerEvaluator` (4 analysis modes, event-driven — no per-tick calls) + `EvidenceAgreementScore`/`DecisionQuality` + `DefaultDecisionPolicy` (Strategy+Forecast+LLM combination, ADR-004-safe)
- [x] `AuditTrail` (append-only) + `DecisionOutcome` research tracking + post-trade analysis (separate, non-mutating record)
- [x] Static import-boundary safety guard + credential-shaped-field guard + CRITICAL SECURITY TESTS + adversarial prompt-injection tests
- [x] Unauthenticated in-process API layer (`/api/v1/ai/analyze`, `/decisions`, `/decisions/{id}`, `/budget`)
- [x] 141 new tests (unit/security/prompt-injection/integration); `ruff`/`black`/`isort`/`mypy --strict` clean
- [ ] DB-backed decision/audit persistence (needs Phase 1)
- [ ] Wiring to real market data / Forecasting Service / Portfolio Service / Risk Engine (needs Phases 3/5/8/13)
- [ ] Auth on the API layer (needs Phase 1)
- [ ] Wiring into the real multi-source Signal Aggregator / Decision Pipeline (needs Phase 10)
- [ ] Historical-simulation/backtest sampling integration (needs Phase 7)
- [ ] AI Intelligence Dashboard / Decision Inspector frontend (needs Phase 14)
- [ ] Ablation / cost-vs-value experiment runner (research follow-up, not yet built)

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

## Phase 9 — AI Advisory Layer (Claude Integration) (blocked on Phases 1–3/5/8/10; logic largely prototyped standalone)

Note: the "AI Advisory / LLM Market Intelligence Engine" section above already implements the evidence packet, provider abstraction, prompt/schema/validation pipeline, cache/rate-limit/budget guard, trigger system, decision policy, and audit trail as a standalone module with no DB/exchange/auth. This phase is still "not started" in the sense that matters for `ROADMAP.md` acceptance criteria — DB-backed persistence and real market/forecast/portfolio/risk wiring — but the core logic does not need to be rewritten, only integrated, when Phases 1–3/5/8/10 land.

- [x] Define `AdvisoryOpinion`-equivalent schema — done standalone as `LLMDecisionContext`/`LLMRawDecision`, see above
- [x] Structured prompt design for market-context summarization — done standalone (`decision-analysis-v1`, versioned)
- [x] Async LLM API client with timeout + caching + rate limiting — done standalone (`OpenRouterProvider` + `DecisionCache` + `RateLimiterGroup`)
- [ ] Per-strategy `advisory_enabled` / `advisory_weight` config — only a platform-wide `LLM_ENABLED` exists today; per-strategy weighting needs the real Signal Aggregator (Phase 10)
- [x] Prompt/response audit logging (secrets/PII excluded) — done standalone (`AuditTrail`, in-memory; `debug_log_prompts` gates raw prompt logging)
- [x] Tests: pipeline functions correctly with Advisory disabled; simulated timeout doesn't block trading — done standalone (141 tests, see above)
- [x] Update `ARCHITECTURE.md` §9.4, `CHANGELOG.md` — status notes added; full "Implemented" marking still needs the DB-backed, pipeline-integrated version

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
