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

## Phase 1 — Foundations (PARTIAL — CI/docker/pre-commit merged from `phase-1-project-scaffold`, see `DECISIONS.md` ADR-020/ADR-021; RBAC/refresh-rotation still open, see ADR-023)

- [x] Scaffold `backend/` and `frontend/` folder structure per `CLAUDE.md` §6 (subset actually needed so far)
- [x] Initialize backend Python project (`backend/pyproject.toml`, `requirements.txt`/`requirements-dev.txt`)
- [x] Initialize frontend TypeScript/Next.js project
- [x] Set up `docker-compose.yml` (API, frontend, PostgreSQL+TimescaleDB, Redis) — config-validated, not build-verified (no Docker daemon in sandbox)
- [x] Configure `pydantic-settings`-based config loading + `.env.example` (backend and frontend)
- [x] Set up structured logging (`structlog`)
- [x] Set up Alembic migrations tooling
- [x] Create base DB schema: `users`, `accounts` — **no `roles`/`user_roles` table yet**
- [~] Implement JWT auth: issuance done (`/auth/register`, `/auth/login`), Argon2id password hashing done; refresh-token *consumption* endpoint not implemented
- [ ] Implement RBAC scaffolding (`admin`/`trader`/`viewer`) — reference design exists on `phase-3-auth-vault` branch, not merged
- [x] Set up GitHub Actions CI (lint, type-check, unit tests, build) — `.github/workflows/ci.yml`
- [x] Add pre-commit hooks (`black`, `isort`, `ruff`, `eslint`, `prettier`)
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

## Phase 4 — Strategy Engine & Technical Indicators ✅ DONE (merged from `phase-6-strategy-signals`, see `DECISIONS.md` ADR-020/ADR-024)

- [x] Define `IStrategy` interface and `StrategySignal` model — `app/strategies/interface.py` (original boundary stub) plus a real `IStrategy` ABC in `app/strategies/base.py`
- [x] Indicator library: SMA/EMA, RSI, MACD, Bollinger Bands, ATR, ADX, ROC, Momentum, VWAP — `app/strategies/features/indicators.py`
- [x] Per-timeframe indicator caching — `app/strategies/features/pipeline.py`'s `FeatureSet`
- [x] Reference strategy #1 (trend-following) — `app/strategies/trend_following.py`
- [x] Reference strategy #2 (mean-reversion) — `app/strategies/mean_reversion.py`
- [x] 3 additional reference strategies (momentum, breakout, DCA) — beyond the ROADMAP minimum of 2
- [ ] Strategy configuration storage (DB-backed, versioned) — configured per-request via `StrategyConfig`, not persisted
- [x] Tests against known fixture windows — `tests/unit/test_strategies.py`, `tests/unit/test_lookahead.py`, `tests/unit/test_warmup.py`, `tests/unit/test_indicators.py`
- [x] Update `DATABASE.md`, `API_REFERENCE.md`, `CHANGELOG.md`, `docs/strategy-engine.md`

## Phase 5 — Risk Engine (PARTIAL — integration boundary + account-level-only gate, see DECISIONS.md ADR-019)

- [ ] Position sizing: fixed-fractional
- [ ] Position sizing: volatility-adjusted
- [x] Exposure caps: per-asset (max position size %, max capital deployed % — account-level only, not portfolio-wide/per-strategy) — `BasicDemoRiskGate` (`app/risk/interface.py`)
- [ ] Max daily loss / drawdown circuit breaker + auto-flatten
- [x] Stop-loss / take-profit enforcement (simulation-side: `app/execution/stops.py` — not risk-engine-mandated on every order yet)
- [x] Trailing-stop management (never moves backward — `app/execution/stops.py::TrailingStopState`/`advance_trailing_stop`)
- [ ] Manual kill switch
- [ ] Automatic kill switch triggers
- [x] Per-mode risk limit configuration — Demo only so far (`DemoAccount.max_position_size_pct`/`max_open_positions`/`max_capital_deployed_pct`); Forward-Test/Live modes don't exist yet
- [x] Unit tests per risk rule (`tests/unit/test_risk_gate.py` — for `BasicDemoRiskGate`'s rules)
- [ ] Integration test: kill switch blocks all order placement (no kill switch exists yet)
- [ ] Update `RISK_ENGINE.md` — done this session (status note added, full engine still spec-only)

## Phase 6 — Execution Engine & Demo Trading ✅ DONE (this session — task-spec "Phase 5")

- [x] OMS: idempotent order submission (client order IDs) — `Order.client_order_id`
- [ ] OMS: retry/backoff on transient errors — N/A for Demo mode (no exchange calls); relevant only once Live mode exists
- [ ] OMS: reconciliation loop — N/A for Demo mode; relevant only once Live mode exists
- [x] `SimulatedExecutionAdapter` — `DemoExecutionEngine` (`app/execution/demo_engine.py`), composing `market_simulator.py`/`stops.py`/`fees.py`/`slippage.py`/`latency.py`/`state_machine.py`
- [x] Wire Demo mode end-to-end (Strategy → Risk → Execution(sim) → Portfolio) — manual/API-driven order placement → `BasicDemoRiskGate` → `DemoExecutionEngine` → `VirtualLedger`/`Position` (no automated Strategy Engine exists yet to originate signals — orders are placed manually via `/api/v1/demo/accounts/{id}/orders` or a replay `on_bar` hook)
- [x] Tests: simulated fills, partials, cancellations — `tests/unit/test_demo_engine.py`, `tests/integration/test_demo_trading_api.py`
- [x] Order state machine (CREATED→SUBMITTED→OPEN→PARTIALLY_FILLED→FILLED, +REJECTED/CANCELLED/EXPIRED/FAILED) with tests for every valid/invalid transition — `app/execution/state_machine.py`, `tests/unit/test_order_state_machine.py`
- [x] Configurable fee model (per exchange/market/order-type/maker-taker/account/strategy) — `app/execution/fees.py` (placeholder default rate, `DECISIONS.md` ADR-016)
- [x] Configurable slippage model (fixed/volatility-adjusted/size-adjusted/order-book-aware) — `app/execution/slippage.py`
- [x] Spread capture at execution time (bid/ask/mid/spread/spread_pct on every `Fill`) — never assumes bid==ask
- [x] Configurable simulated latency — `app/execution/latency.py`
- [x] Partial fills with remainder tracking + reservation — `DECISIONS.md` ADR-018
- [x] Live-market paper trading (CoinDCX ticker/order-book → `DemoExecutionEngine` → virtual fill → virtual portfolio) — `app/services/demo_account_service.py`
- [x] Demo account config (initial capital, base currency, max capital, max position size, max open positions, fees, slippage, latency) — `DemoAccount` model + `/api/v1/demo/accounts` POST
- [x] Demo wallet (available/locked/asset/cash/portfolio value, unrealized/realized P&L, fees paid, total return/%) — `DemoWalletState`, `VirtualLedger.snapshot`
- [x] Trade journal (auto-generated per closed/reduced position) — `TradeJournalEntry`, `demo_trades` table
- [x] Demo dashboard (Overview/Portfolio/Positions/Orders/Trade History/Settings) — `frontend/src/app/demo/`
- [x] Manual demo order placement UI + API, cancel, close position, reset account
- [x] Critical safety test: demo order cannot reach any CoinDCX live order endpoint — `tests/security/test_no_live_execution.py`
- [x] Update `API_REFERENCE.md`, `DATABASE.md`, `SECURITY.md`, `CHANGELOG.md` — done this session

## Phase 7 — Backtesting Engine ✅ DONE (this session — task-spec "Phase 5", combined with Market Replay)

- [ ] Vectorized backtest mode — not implemented; only event-driven exists (adequate at this data scale; vectorized mode would be a performance optimization, not a correctness requirement, for a later phase)
- [x] Event-driven backtest mode — `MarketReplayEngine.run_to_completion` (`app/backtesting/replay.py`) via `BacktestRunner` (`app/backtesting/runner.py`)
- [x] No-look-ahead-bias enforcement (simulation-clock windowing) — `MarketReplayEngine.window()` is the only look-ahead-safe candle-history accessor; `tests/unit/test_replay_engine.py::TestNoLookAhead`
- [x] Backtest job runner + result persistence — synchronous (`POST /api/v1/backtests` runs and returns the result immediately; no async job queue yet, consistent with no Celery/Arq decision made — `DECISIONS.md` open questions), persisted to `backtests`/`backtest_trades`/`backtest_equity_points`
- [ ] Reuse Analytics report format — no separate Analytics Service exists yet (repo Phase 13); `app/backtesting/metrics.py` is the shared computation both Demo and Backtest use today
- [x] Regression tests against known reference strategy/window — determinism tests instead (`tests/unit/test_replay_engine.py::TestDeterminism`); no reference *strategy* exists yet (repo Phase 4) to regression-test against
- [x] Market Replay engine: play/pause/speed control (paused/1x/2x/5x/10x/50x/100x/max), persisted sessions surviving restart — `MarketReplaySession`, `/api/v1/replay/*`
- [x] Performance metrics: total return, cumulative P&L, win/loss rate, avg win/loss, profit factor, max/avg drawdown, recovery factor, avg trade duration, expectancy, volatility, Sharpe/Sortino/Calmar — `app/backtesting/metrics.py`, unavailable metrics labeled `None` + `warnings`, never fabricated
- [x] Reproducibility metadata (dataset/strategy/config/fee/slippage/execution-model/software version + timestamp) — `ReproducibilityMetadata`, persisted per backtest
- [x] Update `TESTING.md`, `CHANGELOG.md` — done this session

## Phase 8 — Forecasting Models ✅ DONE (this session — external task spec "Phase 7"; see `docs/model-selection.md`)

- [x] Research pre-trained models (Chronos-Bolt, Chronos-2, TimesFM, Lag-Llama, TimeGPT) against the task's evaluation criteria — `docs/model-selection.md`
- [x] Define `ForecastModel` interface (initialize/validate_input/prepare_input/forecast/estimate_uncertainty/health_check/metadata/shutdown) — `app/forecasting/interface.py`
- [x] Decide + document model registry approach — `app/forecasting/registry.py` (lazy-singleton, swappable by model_id), `DECISIONS.md`
- [x] Integrate a zero-shot pre-trained model (no training from scratch, per task instructions): `amazon/chronos-bolt-small` — `app/forecasting/chronos_model.py`
- [x] Statistical baselines (naive/drift/moving-average/SES) as mandatory comparison points — `app/forecasting/baselines.py`
- [x] Standardized `Forecast` object with prediction/interval/uncertainty/direction/confidence kept explicitly distinct — `app/forecasting/schema.py`
- [x] Look-ahead-safe input pipeline + data-quality gate — `app/forecasting/input_pipeline.py`
- [x] Inference caching, model health tracking — `app/forecasting/cache.py`, `health.py`
- [x] Optional, disabled-by-default calibration (never fine-tuning) — `app/forecasting/calibration.py`
- [x] Forecast accuracy metrics (MAE/RMSE/MAPE/sMAPE/MASE/directional accuracy/precision/recall/PI coverage) — `app/forecasting/evaluation.py`
- [x] Trading-relevant / incremental-value test, reusing the Strategy Engine's own backtest runner — `app/forecasting/trading_evaluation.py`
- [x] `ForecastAwareStrategy`: forecast can only downgrade a signal to HOLD, never originate/bypass one
- [x] Forecast storage (forecasts/forecast_evaluations tables, migration 0003) — `app/forecasting/storage.py`
- [x] API: `/api/v1/forecasting/{models,forecast,forecasts/{market},health}`
- [x] Forecasting dashboard — `frontend/src/app/forecasting/page.tsx`
- [x] Critical safety tests (no forbidden imports, no order placement, no credential access, no live-trading bypass) — `tests/security/test_forecasting_isolation.py`
- [x] Leakage tests (future-candle injection, gaps, staleness, unsupported horizon all rejected) — `tests/unit/test_forecasting_lookahead.py`
- [x] Reproducibility tests — `test_forecasting_baselines.py`, `test_forecasting_chronos_model.py`
- [ ] Production inference wiring against a real Postgres-backed deployment — only verified against sqlite in this sandbox
- [ ] Latency/perf validation against real Chronos-Bolt weights — could not run in this sandbox (`huggingface.co` blocked by network policy, see `docs/model-selection.md` §9); the adapter's own transformation logic is tested via a mocked pipeline instead
- [x] Update `API_REFERENCE.md`, `DATABASE.md`, `SECURITY.md`, `TESTING.md`, `CHANGELOG.md`, `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ROADMAP.md`, `DECISIONS.md`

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

## Carried-over from this session (Demo Trading / Backtesting / Replay)

- [ ] `tests/integration/test_market_data_service.py::test_ticker_sampling_throttles_db_writes` and `::test_handle_orderbook_event_updates_state_manager_and_samples` were observed intermittently failing in this session's sandbox (reproduced on the unmodified Phase 4 baseline too via `git stash`, so unrelated to this session's changes) while background dev-server processes were competing for resources; the full suite ran green (339/339) consistently once those were stopped. Likely resource-contention flakiness, not a logic bug — worth a closer look if it recurs in CI.
- [ ] Run Alembic migration `0002` against a real PostgreSQL + TimescaleDB instance (only sqlite was available in the session sandbox — upgrade/downgrade/upgrade round-trip verified there).
- [ ] Verify CoinDCX's actual published fee schedule and replace `app/execution/fees.py::DEFAULT_PLACEHOLDER_FEE_RATE` — currently a documented 10bps/10bps placeholder, not CoinDCX's real rate (`DECISIONS.md` ADR-016).
- [ ] Implement the full `RISK_ENGINE.md` Risk Engine (repo Phase 5) — position sizing, portfolio-wide exposure caps, drawdown circuit breaker, kill switch — and wire it in as (or alongside) the `RiskGate` `BasicDemoRiskGate` currently satisfies.
- [ ] Implement the Strategy Engine (repo Phase 4) and wire a real `on_bar` hook into `MarketReplayEngine`/`BacktestRunner` so backtests exercise actual trading logic, not just the execution/portfolio/metrics machinery.
- [ ] Vectorized backtest mode (performance optimization once real strategies make backtests slow enough to matter).
- [ ] A `/api/v1/ws`-based live-paced Market Replay stream (`MarketReplayEngine.run_paced` already exists server-side; only a WebSocket gateway to drive it from the frontend without polling `advance()` is missing) — same underlying gap as the WebSocket-gateway item above.
