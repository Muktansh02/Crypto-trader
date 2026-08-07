# PROJECT_CONTEXT.md — Current Snapshot

This file is a living status snapshot. Update it at the end of every work session so the next session (Claude or human) can resume without re-deriving context. For narrative history of decisions, see `DECISIONS.md`; for the phase plan, see `ROADMAP.md`; for granular tasks, see `TASKS.md`.

**Last updated:** 2026-08-07
**Updated by:** Branch-consolidation + Phase 8 Forecasting session (Claude) — external task spec "Phase 7", repo `ROADMAP.md` Phase 8 (see `DECISIONS.md` ADR-020)

---

## Current Architecture

Full detail in `ARCHITECTURE.md`. Summary: Python/FastAPI backend, React/Next.js/TypeScript frontend, PostgreSQL + TimescaleDB, Redis. Exchange-agnostic core via `ExchangeProvider`/`ExchangeReadOnlyClient` (read-only, no order-placement capability anywhere), CoinDCX as the first implementation, `MockExchangeProvider` for tests.

## What This Session Found and Did

This session started by re-reading `CLAUDE.md` and inspecting the actual repository state, and discovered it did not match this file's own prior narrative: **every phase since Phase 0 had been built on its own independent branch**, forked from the same Phase 0 (docs-only) commit, never merged into another — `phase-1-project-scaffold`, `core-domain-database` (Phase 2), `phase-3-auth-vault`, `phase-4-coindcx-integration`, `phase-5-demo-trading-engine` (built on top of phase-4), and `phase-6-strategy-signals`. Full record in `DECISIONS.md` ADR-020.

With explicit user direction to consolidate all six branches before starting the forecasting work, this session:

1. **Established a trunk**: `phase-5-demo-trading-engine` (already includes `phase-4-coindcx-integration`) — exchange adapter, market data, execution engine, demo trading, backtesting/replay, DB layer. 337/339 tests passing at this point (2 pre-existing failures, see below).
2. **Merged `phase-1-project-scaffold`** additively: CI/CD (`.github/workflows/ci.yml`), pre-commit hooks, Docker (`infra/docker/{backend,frontend}/Dockerfile`), `docker-compose.yml`/`docker-compose.prod.yml`. Kept the trunk's already-working app code (`main.py`, `config.py`, `db/base.py`, frontend page/layout/package.json) over phase-1's earlier, superseded scaffolding wherever both defined the same file; rewrote CI/compose env vars and script names to match the trunk's actual settings. See `DECISIONS.md` ADR-021/ADR-022.
3. **Merged `phase-6-strategy-signals`**: the real Strategy & Signal Intelligence Engine (5 reference strategies, indicator library, feature pipeline, regime detection, ensemble, filters, its own backtest runner). Kept its `Candle`/`Timeframe` types self-contained at `app/strategies/market_types.py` rather than unifying with `app/domain/market.py` — see `DECISIONS.md` ADR-024 before assuming the two are interchangeable.
4. **Surveyed but did not deep-merge `phase-3-auth-vault` and `core-domain-database`**: both redesigned the entire foundational layer (config/db/auth) independently; neither's content (RBAC, refresh-token rotation, portfolio/risk/notification/audit tables) is required by this session's forecasting work, and force-reconciling two independent schema designs risked regressing the trunk's already-tested code for no benefit to the actual task. See `DECISIONS.md` ADR-023. Both branches remain available on `origin/claude/*` as reference for whoever picks up full Phase 1/Phase 2 completion later.
5. **Stabilized the merged backend**: fixed the only mypy error (an orphaned dead file), fixed all lint issues (including one real bug — a stray `%%` in an f-string), and **found and fixed a genuine pre-existing bug** in `MarketDataService`'s sampling throttle that this file previously mis-attributed to "resource contention flakiness" — it was actually a deterministic bug triggered whenever container uptime is below the configured sample interval (`time.monotonic()`'s reference point is undefined, not epoch-relative). See `DECISIONS.md` ADR-025. **461/461 tests now pass**, up from 337/339 at the trunk baseline.
6. **Built the Phase 8 (repo numbering)/"Phase 7" (external spec) Forecasting layer** on top of the consolidated trunk — see below.

## Forecasting Layer (this session's primary deliverable)

<!-- Filled in as the forecasting implementation lands; see TASKS.md for the live checklist and docs/model-selection.md for the model research. -->

## Explicitly NOT Done

- **No real exchange order placement anywhere** — `ExchangeProvider` has no order-placement method; `LIVE_TRADING_ENABLED` hard-clamped `False`; `LiveExecutionEngine` is a permanently disabled stub that raises unconditionally and imports nothing exchange-related.
- **No full Risk Engine** — `BasicDemoRiskGate` enforces only a Demo Account's own configured limits. No position-sizing formula, no portfolio-wide/per-strategy exposure caps, no drawdown circuit breaker, no kill switch.
- **No RBAC/MFA/refresh-token rotation** — surveyed on `phase-3-auth-vault`, not merged (ADR-023).
- **No Forward Testing, Decision Pipeline signal aggregation, AI Advisory, Portfolio/Analytics service, Notifications, Observability** — all still pending.
- **No vectorized backtest mode** — only event-driven (bar-by-bar) backtesting exists, and there are still **two independent backtest runners** (Strategy Engine's own `run_backtest` vs. `app/backtesting/`'s `BacktestRunner`) that are not yet unified.
- **Docker images not build-verified** — config-validated only (`docker compose config`); no Docker daemon in this session's sandbox.

## Next Milestone

Per `ROADMAP.md`'s dependency ordering, the honest next steps after this session are:
1. **Phase 9 — AI Advisory Layer (Claude integration)** — the natural next step per `ROADMAP.md`, now that both the Strategy Engine (Phase 4) and Forecasting (Phase 8) exist for it to advise over.
2. **Phase 5 — Risk Engine (full)** — `BasicDemoRiskGate` is a placeholder; the real engine is a hard prerequisite before Phase 12 (Live Trading).
3. **Finish Phase 1 — RBAC/MFA/refresh-token rotation** — reference designs exist on `phase-3-auth-vault`; still needs a deliberate merge.
4. **Unify the two backtest runners** (Strategy Engine's `run_backtest` vs. `app/backtesting/`'s `BacktestRunner`) before Phase 10 (Decision Pipeline) needs to reuse either.

Confirm with the user before choosing which to start.

## Database Status

Alembic migrations `0001` and `0002` exist and create the schema through Phase 6/7's scope; a forecasting-storage migration was added this session (see `DATABASE.md`). Verified against sqlite; neither has been run against a real Postgres+TimescaleDB instance (none available in the sandbox).

## API Status

Implemented and documented in `API_REFERENCE.md`: `/auth/*`, `/exchange/*`, `/account/*`, `/market/*`, `/health*`, `/demo/*`, `/backtests`, `/replay/*`, and (from the phase-6 merge) `/strategies`, `/signals/generate`, `/regimes/detect`, `/backtests/run` (the Strategy Engine's own stateless, in-memory endpoints — distinct from the persisted `/backtests` above). Forecasting endpoints added this session — see `API_REFERENCE.md`.

## Deployment Status

CI (`.github/workflows/ci.yml`), Docker (`infra/docker/`), and `docker-compose.yml`/`docker-compose.prod.yml` now exist (from the consolidated Phase 1 scaffold) but are config-validated, not build-verified — no Docker daemon in this sandbox. Local dev: `backend/requirements-dev.txt` + venv, `npm install` in `frontend/`.

## Testing Status

Backend: 461 tests (`pytest`), all passing. `ruff check`, `black --check`, and `mypy app` all clean. `isort --check-only` disagrees with `ruff`'s own isort rule on 2 pre-existing files' multi-line import formatting — documented as expected in `pyproject.toml` (ruff is authoritative). Frontend: `vitest`, `next lint`, `tsc --noEmit`, and `next build` all pass. See `TESTING.md` for exact commands.

## Current Blockers

- No Postgres+TimescaleDB instance available in this sandbox to validate migrations against a real hypertable setup.
- No Docker daemon available in this sandbox to build-verify the Docker images/compose stack.
- CoinDCX's live documentation and public API remain unreachable in this session's network environment — the fee schedule used (`app/execution/fees.py`) is a documented placeholder, not a verified CoinDCX rate (`DECISIONS.md` ADR-016).
- Open questions carried over: background job framework (Celery vs Arq), signal-aggregation formula, frontend state-management library, production container orchestration target — see `DECISIONS.md` "Open Questions".

## How to Resume

1. Read `CLAUDE.md`, then this file, then `TASKS.md`.
2. `cd backend && python3 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"` then `pytest -q` to confirm the suite still passes (461/461 — see Testing Status above).
3. `cd frontend && npm install && npm run build` to confirm the frontend still builds.
4. Confirm scope with the user before starting the next phase — see "Next Milestone" above.
