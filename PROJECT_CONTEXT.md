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

Built `backend/app/forecasting/` — pre-trained, zero-shot time-series forecasting as an information source alongside the Strategy Engine, never a trade trigger. Full research and rationale in `docs/model-selection.md`; architecture decisions in `DECISIONS.md` ADR-026 through ADR-029.

- **Selected model**: `amazon/chronos-bolt-small` (48M params, Apache-2.0) via the `chronos-forecasting` PyPI package, CPU-only, kept as an *optional* dependency (`pyproject.toml [forecasting]` extra — not in `requirements.txt`, not installed in CI). Chosen over Chronos-2, TimesFM, and Lag-Llama primarily on Amazon's own documented CPU-latency benchmarks (up to 250x faster than the original autoregressive Chronos); TimeGPT excluded outright as a paid API.
- **Baselines**: naive/drift/moving-average/SES, implemented as plain deterministic functions and also exposed as selectable `ForecastModel`s — the mandatory comparison points the task spec requires before any ML model can be considered useful in isolation.
- **`ForecastModel` interface** (`interface.py`): `initialize`/`validate_input`/`prepare_input`/`forecast`/`estimate_uncertainty`/`health_check`/`metadata`/`shutdown`. `docs/model-selection.md`/`schema.py` document exactly what "prediction interval", "uncertainty", "direction", and "confidence" each do and do not mean — never conflated.
- **Input pipeline**: built on the Strategy Engine's own look-ahead-safe `MarketDataWindow` (ADR-026) rather than inventing a third market-data representation — `market_data_adapter.py` is the one translation seam from `app.domain.market.Candle`. Explicit leakage tests (future-candle injection, gaps, staleness, unsupported horizons) all fail validation as required.
- **`ForecastAwareStrategy`** (`trading_evaluation.py`): the only integration point with the Strategy Engine — can downgrade an existing signal to HOLD (on filter REJECT or forecast-direction disagreement), never originate or upgrade one. `run_incremental_value_test` reuses the Strategy Engine's own no-look-ahead backtest runner to compare strategy-only vs. strategy+forecast over identical candles.
- **API**: `/api/v1/forecasting/{models,forecast,forecasts/{market},health}`. **Dashboard**: `/forecasting` (model/market/horizon selector, current price/direction/expected-return/uncertainty tiles, a custom SVG chart with a dashed prediction line + shaded interval band explicitly labeled "not realized price", predicted-steps/model-health/recent-forecasts tables).
- **Safety**: `tests/security/test_forecasting_isolation.py` proves no forbidden import (`app.exchanges`/`app.execution`/`app.services.credential_vault`), `Forecast` is frozen inert data, no credential-shaped fields, `ForecastAwareStrategy.generate_signal` is proven via AST inspection to construct only `SignalAction.HOLD`, no `live_trading_enabled` reference anywhere in the package.
- **Real bug found via manual browser verification** (not just unit tests): `ForecastingService` originally called blocking `ForecastModel`/registry methods synchronously inside an async FastAPI route handler — a slow/unreachable model load (reproduced live: `huggingface.co` is blocked in this sandbox) stalled the entire event loop indefinitely. Fixed by routing every blocking call through `asyncio.to_thread` with a bounded `asyncio.wait_for` (ADR-029); re-verified live that a hung model now resolves to a clean, visible error within the timeout window instead of hanging the UI.
- **Not done**: a true end-to-end weight download/inference against real Chronos-Bolt weights (`huggingface.co` blocked by this sandbox's network policy — ADR-028); measured real-world latency/memory/trading-value numbers for the model (only the adapter's own transformation logic is verified, via a mocked pipeline shaped like the real library's API); wiring `ForecastAwareStrategy` into any automated order-placement path (no Decision Pipeline exists yet — that's explicitly out of scope per the task's "don't bypass strategies" instruction).

138 of 600 backend tests are forecasting-specific (unit, integration, leakage, safety, reproducibility); 4 of 16 frontend tests cover the new `ForecastChart` component.

## Explicitly NOT Done

- **No real exchange order placement anywhere** — `ExchangeProvider` has no order-placement method; `LIVE_TRADING_ENABLED` hard-clamped `False`; `LiveExecutionEngine` is a permanently disabled stub that raises unconditionally and imports nothing exchange-related. The Forecasting layer cannot reach this path either (see above).
- **No full Risk Engine** — `BasicDemoRiskGate` enforces only a Demo Account's own configured limits. No position-sizing formula, no portfolio-wide/per-strategy exposure caps, no drawdown circuit breaker, no kill switch.
- **No RBAC/MFA/refresh-token rotation** — surveyed on `phase-3-auth-vault`, not merged (ADR-023).
- **No Forward Testing, Decision Pipeline signal aggregation, AI Advisory, Portfolio/Analytics service, Notifications, Observability** — all still pending.
- **No vectorized backtest mode** — only event-driven (bar-by-bar) backtesting exists, and there are still **two independent backtest runners** (Strategy Engine's own `run_backtest` vs. `app/backtesting/`'s `BacktestRunner`) that are not yet unified — the forecasting layer's incremental-value test uses the Strategy Engine's runner specifically (ADR-026).
- **Docker images not build-verified** — config-validated only (`docker compose config`); no Docker daemon in this session's sandbox.
- **No automated forecast/strategy-driven demo order placement** — `ForecastAwareStrategy` exists and is tested but isn't wired to `DemoAccountService`; that's the Decision Pipeline's job (Phase 10, unstarted).

## Next Milestone

Per `ROADMAP.md`'s dependency ordering, the honest next steps after this session are:
1. **Phase 9 — AI Advisory Layer (Claude integration)** — the natural next step per `ROADMAP.md`, now that both the Strategy Engine (Phase 4) and Forecasting (Phase 8) exist for it to advise over.
2. **Phase 5 — Risk Engine (full)** — `BasicDemoRiskGate` is a placeholder; the real engine is a hard prerequisite before Phase 12 (Live Trading).
3. **Finish Phase 1 — RBAC/MFA/refresh-token rotation** — reference designs exist on `phase-3-auth-vault`; still needs a deliberate merge.
4. **Unify the two backtest runners** (Strategy Engine's `run_backtest` vs. `app/backtesting/`'s `BacktestRunner`) before Phase 10 (Decision Pipeline) needs to reuse either.

Confirm with the user before choosing which to start.

## Database Status

Alembic migrations `0001`/`0002`/`0003` exist and create the schema through Phase 8's scope (`0003` adds `forecasts`/`forecast_evaluations` — see `DATABASE.md` §3.3). All three verified against sqlite (upgrade/downgrade/upgrade round-trip); none has been run against a real Postgres+TimescaleDB instance (none available in the sandbox).

## API Status

Implemented and documented in `API_REFERENCE.md`: `/auth/*`, `/exchange/*`, `/account/*`, `/market/*`, `/health*`, `/demo/*`, `/backtests`, `/replay/*`, `/strategies`, `/signals/generate`, `/regimes/detect`, `/backtests/run` (the Strategy Engine's own stateless, in-memory endpoints — distinct from the persisted `/backtests` above), and `/forecasting/{models,forecast,forecasts/{market},health}` (this session).

## Deployment Status

CI (`.github/workflows/ci.yml`), Docker (`infra/docker/`), and `docker-compose.yml`/`docker-compose.prod.yml` now exist (from the consolidated Phase 1 scaffold) but are config-validated, not build-verified — no Docker daemon in this sandbox. Local dev: `backend/requirements-dev.txt` + venv, `npm install` in `frontend/`.

## Testing Status

Backend: 600 tests (`pytest`), all passing (138 forecasting-specific). `ruff check`, `black --check`, and `mypy app` all clean. `isort --check-only` disagrees with `ruff`'s own isort rule on 2 pre-existing files' multi-line import formatting — documented as expected in `pyproject.toml` (ruff is authoritative). Frontend: 16 tests (`vitest`), `next lint`, `tsc --noEmit`, and `next build` all pass. Forecasting dashboard manually verified in a real headless-Chromium browser session against the live backend (see Forecasting Layer section above for the bug that verification caught). See `TESTING.md` for exact commands.

## Current Blockers

- No Postgres+TimescaleDB instance available in this sandbox to validate migrations against a real hypertable setup.
- No Docker daemon available in this sandbox to build-verify the Docker images/compose stack.
- CoinDCX's live documentation and public API remain unreachable in this session's network environment — the fee schedule used (`app/execution/fees.py`) is a documented placeholder, not a verified CoinDCX rate (`DECISIONS.md` ADR-016).
- Open questions carried over: background job framework (Celery vs Arq), signal-aggregation formula, frontend state-management library, production container orchestration target — see `DECISIONS.md` "Open Questions".

## How to Resume

1. Read `CLAUDE.md`, then this file, then `TASKS.md`.
2. `cd backend && python3 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"` (add `,forecasting` for the optional Chronos-Bolt dependency) then `pytest -q` to confirm the suite still passes (600/600 — see Testing Status above).
3. `cd frontend && npm install && npm run build` to confirm the frontend still builds.
4. Confirm scope with the user before starting the next phase — see "Next Milestone" above.
