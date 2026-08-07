# CHANGELOG.md

All notable changes to this project are recorded here, most recent first. Format loosely follows [Keep a Changelog](https://keepachangelog.com/); dates are in `YYYY-MM-DD`.

## [Unreleased]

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
