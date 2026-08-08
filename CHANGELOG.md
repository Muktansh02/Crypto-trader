# CHANGELOG.md

All notable changes to this project are recorded here, most recent first. Format loosely follows [Keep a Changelog](https://keepachangelog.com/); dates are in `YYYY-MM-DD`.

## [Unreleased]

### Added — 2026-08-08 (Risk Engine branch merged onto trunk; external task label "Phase 9")
- **Risk, Position Sizing & Capital Management Engine** (`backend/app/{domain/risk.py,risk,api/v1/risk_router.py}`), merged onto the consolidated trunk from its own independent branch (see `DECISIONS.md` ADR-030) — a standalone, DB/exchange-independent module built on top of the existing Strategy & Signal Intelligence Engine's `Signal`/`PositionState` models:
  - `app/domain/risk.py`: `RiskDecision` (structurally cannot approve more than requested), `RiskStatus`/`TriggeredRule`/`CircuitBreakerType`, `CircuitBreakerState`/`Event`, `EmergencyStopEvent`, `RiskConfigChangeEvent`, `CapitalSnapshot`, `ExposureSnapshot`.
  - `app/risk/config.py`: versioned, validated `RiskConfiguration` with hard platform ceilings that bound every profile including AGGRESSIVE; `conservative`/`balanced`/`aggressive`/`default_safe` factories; `LIVE_TRADING_ENABLED=False`/`DEMO_ONLY=True` constants.
  - `app/risk/context.py`: `RiskDecisionContext` — the Decision Context input, reusing existing Strategy Engine models rather than duplicating them.
  - `app/risk/position_sizing.py`: fixed-capital/%, risk-per-trade, ATR-based, volatility-/confidence-/liquidity-adjusted sizing methods; `select_position_size` always picks the safest (minimum) valid candidate.
  - `app/risk/state.py`: thread-safe `CapitalLedger` (atomic, race-free reservation), tz-aware daily/weekly `LossLimitTracker`, `DrawdownTracker` (manual-reset recovery), `OrderFrequencyTracker`, `CooldownTracker`, `LossStreakTracker`, `CircuitBreakerRegistry` (all 9 breaker types), `EmergencyStopController`, `KillSwitch` (env-forceable, default off), `PositionTracker`.
  - `app/risk/rules.py`: pure gate checks — data quality/staleness, spot-only short protection, stop-loss/take-profit/risk-reward validation, spread/slippage/volatility/liquidity, evidence- and regime-based risk multipliers (never unlimited from high confidence).
  - `app/risk/pipeline.py`: `RiskEngine.evaluate()` — the full ordered, non-bypassable gate, atomic under one lock so concurrent evaluations cannot double-spend capital; administrative controls (config revision, emergency stop, kill switch, drawdown reset) and Execution Engine bookkeeping hooks (`update_equity`, `record_exit`).
  - `app/risk/audit.py`: in-memory, bounded, append-only `RiskEventLog`.
  - `app/risk/security_guard.py`: import-boundary reuse + credential-field blocklist backing the CRITICAL SECURITY TESTS.
  - `app/api/v1/risk_router.py` + `risk_schemas.py`: unauthenticated, in-process FastAPI endpoints for config/profile, evaluate, exposure, circuit breakers, emergency stop, kill switch, and audit-log/rejected-trade endpoints; mounted directly on `app` in `app/main.py` (own explicit `/api/v1/risk` prefix) alongside the existing `api_router`.
  - `backend/tests/`: 124 tests (unit/integration/security) — every `RiskConfiguration` validation branch and hard ceiling, every sizing method, every state tracker, every pipeline rule/branch, real-thread concurrency tests proving atomic capital reservation, the API layer, and the CRITICAL tests named explicitly in the task spec (capital safety incl. concurrency, drawdown, daily loss, stop-loss-required, live-safety).
  - New doc: `docs/risk-engine.md` — architecture, design rationale, and known limitations.
- Documentation updates reflecting the above: `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `RISK_ENGINE.md`, `SECURITY.md` §11c, `TASKS.md`, `ROADMAP.md` Phase 5, `DECISIONS.md` (ADR-030).

### Notes — 2026-08-08
- This module was built under a task-supplied label of "Phase 9," which does **not** match this repository's own `ROADMAP.md`/`TASKS.md` phase numbering (Phase 5 = Risk Engine there; Phase 9 = AI Advisory Layer). See `docs/risk-engine.md` §0 and `DECISIONS.md` ADR-030 for the full accounting. It is **not yet unified** with the pre-existing `BasicDemoRiskGate` that `DemoExecutionEngine`'s order path actually consults — that unification is Decision Pipeline (repo Phase 10) scope. No database, authentication, or real Portfolio Service wiring was added. Live trading remains categorically disabled (`LIVE_TRADING_ENABLED=False`, `DEMO_ONLY=True`).

### Added — 2026-08-07 (Phase 8 — Forecasting Models; external task spec "Phase 7")

Pre-trained time-series forecasting layer (`backend/app/forecasting/`) as an information source alongside the Strategy Engine — never a trade trigger, never able to bypass the strategy/signal layer, execution, or credentials. Full research and model-selection rationale in `docs/model-selection.md`; architecture decisions in `DECISIONS.md` ADR-026 through ADR-029.

- **Selected model**: `amazon/chronos-bolt-small` (48M params, Apache-2.0) via `chronos-forecasting`, CPU-only, kept as an *optional* dependency (`pyproject.toml [forecasting]` extra) since nothing else in the layer needs `torch`. Chosen over Chronos-2/TimesFM/Lag-Llama primarily on Amazon's documented CPU-latency benchmarks; TimeGPT excluded as a paid API.
- **Baselines**: naive, drift, moving-average, SES — the mandatory comparison points, implemented as plain deterministic functions and also selectable as `ForecastModel`s.
- **Core**: `ForecastModel` adapter interface, standardized `Forecast` object (prediction/interval/uncertainty/direction/confidence kept explicitly distinct), look-ahead-safe input pipeline (built on the Strategy Engine's own `MarketDataWindow`), lazy-loading model registry, TTL inference cache, per-model health tracking, optional disabled-by-default calibration (never fine-tuning), forecast accuracy metrics (MAE/RMSE/MAPE/sMAPE/MASE/directional accuracy/precision/recall/PI coverage).
- **Strategy Engine integration**: `ForecastAwareStrategy` — can only downgrade an existing signal to HOLD, never originate or upgrade one; `run_incremental_value_test` reuses the Strategy Engine's own no-look-ahead backtest runner to compare strategy-only vs. strategy+forecast over identical candles.
- **Persistence**: `forecasts`/`forecast_evaluations` tables (migration `0003`).
- **API**: `/api/v1/forecasting/{models,forecast,forecasts/{market},health}`.
- **Frontend**: `/forecasting` dashboard — model/market/horizon selector, current price/direction/expected-return/uncertainty tiles, a custom SVG chart (dashed prediction line + shaded interval band, explicitly labeled as prediction, never drawn as realized history), predicted-steps/model-health/recent-forecasts tables.
- **Safety**: `tests/security/test_forecasting_isolation.py` — no forbidden imports, `Forecast` is frozen inert data, no credential-shaped fields, `ForecastAwareStrategy.generate_signal` statically proven (AST inspection) to construct only `SignalAction.HOLD`, no `live_trading_enabled` reference anywhere in the package.
- **Bug found via manual browser verification**: `ForecastingService` called blocking `ForecastModel`/registry methods synchronously inside an async route handler, so a slow/unreachable model load stalled FastAPI's entire event loop indefinitely (reproduced live — `huggingface.co` is blocked in this sandbox). Fixed with `asyncio.to_thread` + a bounded `asyncio.wait_for` (see `DECISIONS.md` ADR-029); re-verified live that it now resolves to a clean error within the timeout instead of hanging.

138 new forecasting-specific tests (unit, integration, explicit leakage tests, reproducibility tests) — **600/600 backend tests pass**. 4 new frontend tests for `ForecastChart` — **16/16 frontend tests pass**. `ruff`/`black`/`mypy`/`tsc`/`eslint` all clean.

### Notes
- A true end-to-end Chronos-Bolt weight download/inference could not be exercised in this session's sandbox — `huggingface.co` is blocked by the network egress policy (verified directly). The adapter's own transformation logic is verified against a mocked pipeline shaped exactly like the real, installed `chronos-forecasting==2.3.1` package's API (confirmed via `help()` introspection before writing the adapter). No measured real-world latency/memory/trading-value numbers exist yet for the live model — see `docs/model-selection.md` §9 and `DECISIONS.md` ADR-028.
- `ForecastAwareStrategy` is not wired into any automated order-placement path — no Decision Pipeline exists yet (repo `ROADMAP.md` Phase 10) to originate a trade from a signal source unattended.
- Next milestone: Phase 9 (AI Advisory Layer / Claude integration) — see `PROJECT_CONTEXT.md`.

### Changed — 2026-08-07 (Branch consolidation)

Discovered that every phase since Phase 0 had been built on its own independent branch (forked from the Phase 0 docs commit, never merged into another) rather than the linear, integrated history this file's own narrative assumed — see `DECISIONS.md` ADR-020. Consolidated six branches onto one trunk before starting the Phase 8/"Phase 7" forecasting work:

- **Trunk**: `phase-5-demo-trading-engine` (already includes `phase-4-coindcx-integration`).
- **+ `phase-1-project-scaffold`**: CI/CD (`.github/workflows/ci.yml`), Docker (`infra/docker/`), `docker-compose.yml`/`.prod.yml`, pre-commit hooks — merged additively, keeping the trunk's already-working app code over phase-1's earlier scaffolding. Fixed a broken `pyproject.toml` (`readme = "../README.md"` broke `pip install -e .`; missing `[project.dependencies]`), rewrote CI/compose env vars to match the trunk's actual `Settings` fields, added `output: "standalone"` to `next.config.mjs` so the frontend production Docker image builds. See `DECISIONS.md` ADR-021/ADR-022.
- **+ `phase-6-strategy-signals`**: the real Strategy & Signal Intelligence Engine (5 reference strategies, indicator library, feature pipeline, regime detection, ensemble, filter chain, its own backtest runner) — repo `ROADMAP.md` Phase 4 is now complete. Kept its `Candle`/`Timeframe` types self-contained (`app/strategies/market_types.py`) rather than unifying with `app/domain/market.py`. See `DECISIONS.md` ADR-024.
- **`phase-3-auth-vault` and `core-domain-database`** (Phase 2's fuller schema): surveyed, not deep-merged — both redesigned the entire foundational layer independently and neither's content is required by the forecasting work this session actually needed to build. See `DECISIONS.md` ADR-023.
- **Stabilization**: fixed the only mypy error (dead code left over from the phase-1 merge), all ruff/black findings, and a genuine pre-existing bug in `MarketDataService`'s sampling throttle (`time.monotonic()` compared against a `0.0` "never sampled" sentinel — wrongly throttled the first sample whenever container uptime was below the configured interval; this file's Known Issues previously mis-attributed the resulting test failures to "resource contention"). See `DECISIONS.md` ADR-025. **461/461 backend tests pass**, up from 337/339 at the trunk baseline.

### Added — 2026-08-07 (Demo Trading Engine, Market Replay & Backtesting Foundation)

External task spec "Phase 5" — implements this repo's `ROADMAP.md` Phase 6 (Execution Engine & Demo Trading) and Phase 7 (Backtesting Engine) in full, plus integration-boundary-only interfaces for Phase 4 (Strategy Engine) and Phase 5 (Risk Engine). See `DECISIONS.md` ADR-015 for the phase-numbering mapping and ADR-016 through ADR-019 for the other significant decisions made this session.

**Safety (task spec's mandatory critical safety test):** a demo order cannot reach any CoinDCX live order endpoint. `app/execution/demo_engine.py` and `app/execution/live_engine.py` import nothing from `app/exchanges/` or any HTTP client. `LiveExecutionEngine` raises unconditionally from every method. `Settings.live_trading_enabled` remains hard-clamped `False`. Proven in `tests/security/test_no_live_execution.py` (static import analysis + structural isolation + behavioral checks + a full demo-order-lifecycle integration test with the CoinDCX HTTP transport monkeypatched to raise if invoked at all).

- **Backend** (`backend/`, new packages):
  - `app/domain/trading.py`: `Order`/`Fill`/`Position`/`DemoWalletState`/`TradeJournalEntry`/`TrailingStopConfig` domain models.
  - `app/execution/`: order state machine (every valid/invalid transition tested), configurable fee/slippage/latency models (documented placeholder defaults), market/limit order simulator (real order-book walk, or a documented synthetic-candle-volume fallback for backtesting), stop-loss (fixed-price/fixed-%/ATR)/take-profit/trailing-stop (never retreats), `DemoExecutionEngine` (fully implemented) + `LiveExecutionEngine` (permanently disabled stub).
  - `app/strategies/interface.py`, `app/risk/interface.py`: `IStrategy`/`StrategySignal` and `RiskDecision`/`RiskGate`/`BasicDemoRiskGate` — integration boundaries only, no real strategy or full risk engine.
  - `app/events/`: lightweight in-process event bus + domain events.
  - `app/portfolio/`: `VirtualLedger` (cash accounting with order-quantity reservation to prevent double-spend across concurrent open orders), position engine (weighted-average entry, realized P&L), P&L helpers.
  - `app/backtesting/`: `MarketReplayEngine` (deterministic, no-look-ahead-by-construction, play/pause/1x–100x/max speed), `BacktestRunner`, `metrics.py` (full performance suite — total return, win/loss rate, profit factor, drawdown, Sharpe/Sortino/Calmar, etc. — labels a metric unavailable rather than fabricating it when the sample size is insufficient).
  - Database: 12 new tables (`demo_accounts`, `demo_wallets`, `demo_orders`, `demo_fills`, `demo_positions`, `demo_trades`, `demo_portfolio_snapshots`, `backtests`, `backtest_trades`, `backtest_equity_points`, `market_replay_sessions`, `execution_events` — migration `0002`) + full recovery-after-restart support (`app/db/demo_repository.py`).
  - Services: `demo_account_service.py`, `backtest_service.py`, `replay_service.py` — DB-transaction-owning orchestration; nothing here ever trusts a client-supplied balance/price/P&L.
  - API: `/api/v1/demo/*` (accounts, portfolio, positions, orders incl. manual placement/cancel/conditional-re-evaluation, trade journal), `/api/v1/backtests` (run/list/detail), `/api/v1/replay/*` (session lifecycle).
  - 224 new tests (unit + integration + a dedicated `tests/security/` package); full suite 339 tests, all passing (339/339, verified across repeated runs — see `TESTING.md` §8 for a note on transient flakiness observed once under background resource contention). `ruff`/`black`/`mypy` clean.
- **Frontend** (`frontend/`): `/demo` (overview + create account), `/demo/[id]` (Portfolio/Positions/Orders/Trade History/Settings tabs, manual order placement form), `/demo/[id]/replay` (Market Replay controls), `/demo/backtests` (run + list + detail view). Verified end-to-end in a real browser this session (golden path: create account → place market order → portfolio updates → close position → trade journal records correct net P&L). `npm run build`/`lint`/`tsc --noEmit`/`vitest run` all pass.
- **Documentation:** `DECISIONS.md` ADR-015 through ADR-019 (phase-numbering mapping, fee-schedule placeholder, synthetic-liquidity model, order-reservation model, asset-holdings-via-Position consolidation); updates to `PROJECT_CONTEXT.md`, `CLAUDE.md`, `ROADMAP.md`, `ARCHITECTURE.md`, `DATABASE.md`, `API_REFERENCE.md`, `SECURITY.md`, `RISK_ENGINE.md`, `TESTING.md`, `TASKS.md`.

### Notes
- Two backend tests (`tests/integration/test_market_data_service.py::test_ticker_sampling_throttles_db_writes`, `::test_handle_orderbook_event_updates_state_manager_and_samples`) were observed intermittently failing while background dev-server processes were running (reproduced on the unmodified Phase 4 baseline too, so unrelated to this session's code) — the suite ran green consistently once those processes were stopped; tracked in `TASKS.md` in case the flakiness recurs.
- CoinDCX's real fee schedule remains unverified (network still unreachable in this session's sandbox, same as ADR-009) — `app/execution/fees.py`'s default rate is an explicitly documented placeholder, not CoinDCX's actual published schedule.
- Next milestone: Phase 4 (Strategy Engine) is now the highest-value next step — the Execution Engine and Backtesting foundation it will plug into already exist and are tested. The full Risk Engine (Phase 5) remains a hard prerequisite before Live Trading (Phase 12) can be considered. See `PROJECT_CONTEXT.md`.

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
