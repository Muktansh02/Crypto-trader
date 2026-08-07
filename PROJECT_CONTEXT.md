# PROJECT_CONTEXT.md — Current Snapshot

This file is a living status snapshot. Update it at the end of every work session so the next session (Claude or human) can resume without re-deriving context. For narrative history of decisions, see `DECISIONS.md`; for the phase plan, see `ROADMAP.md`; for granular tasks, see `TASKS.md`.

**Last updated:** 2026-08-07
**Updated by:** Demo Trading Engine, Market Replay & Backtesting Foundation session (Claude) — external task spec "Phase 5", repo `ROADMAP.md` Phases 6+7 (see `DECISIONS.md` ADR-015)

---

## Current Architecture

Full detail in `ARCHITECTURE.md`. Summary: Python/FastAPI backend, React/Next.js/TypeScript frontend, PostgreSQL + TimescaleDB, Redis. Exchange-agnostic core via `ExchangeProvider`/`ExchangeReadOnlyClient` (read-only, no order-placement capability anywhere), CoinDCX as the first implementation, `MockExchangeProvider` for tests. **New this session:** a fully simulated Demo Trading Engine, Market Replay engine, and Backtesting foundation — none of it can reach a real exchange order endpoint (see Safety Boundary below). The full Decision Pipeline, Risk Engine, and Strategy Engine remain design-only beyond thin integration-boundary interfaces.

## Completed Work (this session)

Starting state: Phases 0, 1 (partial), 2, 3 existed (CoinDCX integration + market data, 115 backend tests). This session built, from nothing:

**Backend (`backend/`, Python 3.11, FastAPI, SQLAlchemy 2.0 async) — new packages:**
- `app/domain/trading.py`: `Order`/`Fill`/`Position`/`DemoWalletState`/`TradeJournalEntry`/`TrailingStopConfig` — exchange-neutral, `Decimal`-only, mirrors the `app/domain/market.py` style.
- `app/execution/`: `state_machine.py` (order lifecycle, every valid/invalid transition tested), `fees.py`/`slippage.py`/`latency.py` (configurable, documented-placeholder-default models), `market_simulator.py` (order-book-walk or synthetic-candle-volume fills, spread/mid capture, limit-crossing evaluation with no look-ahead), `stops.py` (fixed-price/fixed-%/ATR stop-loss, take-profit incl. risk/reward targets, trailing-stop that never retreats), `interface.py` (`ExecutionEngine` ABC), `demo_engine.py` (`DemoExecutionEngine` — the only fully implemented engine), `live_engine.py` (`LiveExecutionEngine` — permanently disabled stub, no exchange-client import anywhere in the module).
- `app/strategies/interface.py`, `app/risk/interface.py`: integration-boundary-only interfaces for the future Strategy Engine (repo Phase 4) and Risk Engine (repo Phase 5) — `BasicDemoRiskGate` is the one concrete `RiskGate`, enforcing only a Demo Account's own configured account-level limits.
- `app/events/`: lightweight synchronous in-process pub/sub (`EventBus`) + domain event types.
- `app/portfolio/`: `VirtualLedger` (cash accounting, order-quantity reservation to prevent double-spend — `DECISIONS.md` ADR-018), `position_engine.py` (open/increase/reduce/close, weighted-average entry, realized P&L), `pnl.py`.
- `app/backtesting/`: `replay.py` (`MarketReplayEngine` — deterministic, single-symbol, `window()` is the only look-ahead-safe candle accessor), `runner.py` (`BacktestRunner`, reuses the replay engine + `DemoExecutionEngine` directly), `metrics.py` (full performance-metrics suite, labels a metric `None`+warning rather than fabricating it when the sample size is insufficient).
- `app/db/models.py` (+12 tables): `demo_accounts`, `demo_wallets`, `demo_orders`, `demo_fills`, `demo_positions`, `demo_trades`, `demo_portfolio_snapshots`, `backtests`, `backtest_trades`, `backtest_equity_points`, `market_replay_sessions`, `execution_events`. Deliberately **no** separate asset-balances table — `demo_positions` is the sole source of truth for holdings (`DECISIONS.md` ADR-019).
- `app/db/demo_repository.py`: persistence for all of the above, including full account-state recovery after a restart (`load_ledger`/`load_open_orders`/`load_positions`, with `locked_asset_quantities` *derived* from currently-open SELL orders rather than stored redundantly).
- `app/db/repository.py`: added `get_candles` (read path for historical OHLCV, used by backtesting/replay).
- `alembic/versions/0002_phase5_demo_trading_schema.py`: the above schema — upgrade/downgrade/upgrade round-trip verified against sqlite.
- `app/services/demo_account_service.py`, `backtest_service.py`, `replay_service.py`: DB-transaction-owning orchestration wiring the pure engines above to persistence and live CoinDCX market data.
- `app/api/v1/demo.py`, `backtests.py`, `replay.py`: versioned REST endpoints. Every response value is server-computed — no endpoint accepts a client-supplied balance/price/P&L (task spec §"Frontend API Safety").
- **224 new backend tests** (unit + integration + a dedicated `tests/security/` package), all passing; `ruff`/`black`/`mypy` clean. Full suite: 339/339 tests pass, verified across repeated runs (2 tests showed transient flakiness once under background dev-server resource contention — see Testing Status below).
- **Mandatory critical safety test passes**: `tests/security/test_no_live_execution.py` proves a demo order cannot reach any CoinDCX live order endpoint (static import analysis + structural isolation + behavioral `LiveExecutionEngine` checks + a full demo-order-lifecycle integration test with the shared CoinDCX HTTP transport monkeypatched to raise if ever invoked).

**Frontend (`frontend/`, Next.js 14.2.35, TypeScript strict, Tailwind):**
- `/demo` — overview: list/create demo accounts.
- `/demo/[id]` — account dashboard: Portfolio, Positions (manual close), Orders (manual place market/limit/stop-loss/take-profit/stop-limit order form + open/history tables + cancel + re-evaluate), Trade History, Settings (config display + reset).
- `/demo/[id]/replay` — Market Replay: create sessions, set speed, advance, pause.
- `/demo/backtests` — run a backtest, list past runs, view detail (metrics with unavailable ones clearly labeled, not fabricated).
- `lib/format.ts`: shared numeric-string formatting (backend returns `NUMERIC(38,18)` decimal strings verbatim).
- Verified end-to-end in a real headless-Chromium browser session against the real backend (register → create account → place market order → portfolio updates → close position → trade journal records correct net P&L → backtests page renders), console checked clean. `npm run build`, `npm run lint`, `tsc --noEmit`, and `vitest run` all pass.

**Docs:** this file, `CLAUDE.md`, `DECISIONS.md` (6 new ADRs, 015–019 plus one renumbering fix), `TASKS.md`, `ROADMAP.md`, `ARCHITECTURE.md`, `DATABASE.md`, `API_REFERENCE.md`, `SECURITY.md`, `RISK_ENGINE.md`, `TESTING.md`, `CHANGELOG.md`.

## Explicitly NOT Done

- **No real exchange order placement anywhere** — unchanged from Phase 2/3/4: `ExchangeProvider` has no order-placement method; `LIVE_TRADING_ENABLED` hard-clamped `False`; `LiveExecutionEngine` (new this session) is a permanently disabled stub that raises unconditionally and imports nothing exchange-related.
- **No real Strategy Engine** — only `IStrategy`/`StrategySignal` interfaces exist (`app/strategies/interface.py`); no concrete strategy, no indicator library beyond ATR, no strategy configuration storage. Orders are placed manually (via API/UI) or by a replay `on_bar` hook a caller supplies — nothing originates a signal unattended.
- **No full Risk Engine** — `BasicDemoRiskGate` enforces only a Demo Account's own configured limits (max position size %, max open positions, max capital deployed %, available balance). No position-sizing formula, no portfolio-wide/per-strategy exposure caps, no drawdown circuit breaker, no kill switch.
- **No Forward Testing, Decision Pipeline signal aggregation, Forecasting, AI Advisory, Portfolio/Analytics service, Notifications, Observability, RBAC/MFA, CI/CD, docker-compose** — all still pending, unchanged or only incidentally touched this session.
- **No vectorized backtest mode** — only event-driven (bar-by-bar) backtesting exists.

## Next Milestone

Per `ROADMAP.md`'s dependency ordering, the honest next steps are, in priority order:
1. **Finish Phase 1 — Foundations** (CI/CD, docker-compose, RBAC/MFA, pre-commit hooks) — still overdue from Phase 2/3, unchanged this session.
2. **Phase 4 — Strategy Engine & Technical Indicators** — now the highest-value next step, since the Execution Engine (Phase 6) and Backtesting (Phase 7) it will plug into already exist and are tested; a real strategy would immediately make backtests meaningful instead of execution-machinery-only.
3. **Phase 5 — Risk Engine (full)** — `BasicDemoRiskGate` is a placeholder; the real engine (position sizing, exposure caps, drawdown circuit breaker, kill switch) is still open and is a hard prerequisite before Phase 12 (Live Trading) can even be considered.

Confirm with the user before choosing which to start.

## Database Status

Alembic migrations `0001` and `0002` both exist and create the full schema through this session's scope (see `DATABASE.md`). Verified against sqlite (tests + a manual upgrade/downgrade/upgrade round-trip); neither has been run against a real Postgres+TimescaleDB instance (none available in the sandbox) — do that before relying on the hypertable/retention-policy statements in a real environment.

## API Status

Implemented and documented in `API_REFERENCE.md`: `/auth/*`, `/exchange/*`, `/account/*`, `/market/*`, `/health*` (unchanged), plus new this session: `/demo/*` (accounts/portfolio/positions/orders/trades — fully simulated), `/backtests` (run + list + detail), `/replay/*` (session lifecycle). All require a Bearer JWT. Still no order-management endpoint anywhere that touches a real exchange.

## Deployment Status

Unchanged — still **not provisioned**. No docker-compose, no CI. Local dev for this session's verification used a temporary launcher script (not committed) that swaps `app.main.CoinDCXProvider` for `MockExchangeProvider` so ticker/order-book calls work without live CoinDCX network access (unreachable in this sandbox, same as prior sessions).

## Testing Status

Backend: 339 tests (`pytest`), all passing (339/339, verified across repeated runs). Two tests in `tests/integration/test_market_data_service.py` showed transient failures once while background dev-server processes were competing for resources (reproduced on the unmodified Phase 4 baseline too at the time, so unrelated to this session's code) — not reproducible once those processes were stopped. `ruff check`, `black --check`, and `mypy` all clean. `isort --check-only` disagrees with `ruff`'s own isort rule on 2 files' multi-line import formatting — documented as expected in `pyproject.toml` (ruff is authoritative). Frontend: 9 tests (`vitest`), `next lint`, `tsc --noEmit`, and `next build` all pass; golden path manually verified in a real browser this session. See `TESTING.md` for exact commands and the full breakdown of new test coverage.

## Current Blockers

- No Postgres+TimescaleDB instance available in this sandbox to validate migrations `0001`/`0002` against a real hypertable setup (carried over from Phase 2/3).
- CoinDCX's live documentation and public API remain unreachable in this session's network environment — the fee schedule used (`app/execution/fees.py`) is a documented placeholder, not a verified CoinDCX rate (`DECISIONS.md` ADR-016).
- Carried over from Phase 0/2/3: background job framework (Celery vs Arq — relevant now for an async backtest job queue, still deferred; `POST /api/v1/backtests` runs synchronously), model registry approach, signal-aggregation formula, frontend state-management library, production container orchestration target — all still open, see `DECISIONS.md` "Open Questions".

## How to Resume

1. Read `CLAUDE.md`, then this file, then `TASKS.md`.
2. `cd backend && python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements-dev.txt` then `pytest -q` to confirm the suite still passes (339/339 — see Testing Status above; if 2 tests in `test_market_data_service.py` fail, check for resource contention from other running processes before assuming a regression).
3. `cd frontend && npm install && npm run build` to confirm the frontend still builds.
4. Confirm scope with the user before starting the next phase — see "Next Milestone" above.
