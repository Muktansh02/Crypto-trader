# PROJECT_CONTEXT.md — Current Snapshot

This file is a living status snapshot. Update it at the end of every work session so the next session (Claude or human) can resume without re-deriving context. For narrative history of decisions, see `DECISIONS.md`; for the phase plan, see `ROADMAP.md`; for granular tasks, see `TASKS.md`.

**Last updated:** 2026-08-08
**Updated by:** Branch-consolidation session (Claude) — merged the two remaining independently-built branches, `phase-9-risk-engine` (external label "Phase 9", repo `ROADMAP.md` Phase 5) and `phase-8-llm-market-intelligence` (external label "Phase 8", repo `ROADMAP.md` Phase 9), onto the consolidated trunk (see `DECISIONS.md` ADR-030/ADR-031)

---

## Current Architecture

Full detail in `ARCHITECTURE.md`. Summary: Python/FastAPI backend, React/Next.js/TypeScript frontend, PostgreSQL + TimescaleDB, Redis. Exchange-agnostic core via `ExchangeProvider`/`ExchangeReadOnlyClient` (read-only, no order-placement capability anywhere), CoinDCX as the first implementation, `MockExchangeProvider` for tests.

## What This Session Found and Did

This session started by re-reading `CLAUDE.md` and inspecting the actual repository state, and discovered it did not match this file's own prior narrative: **every phase since Phase 0 had been built on its own independent branch**, forked from the same Phase 0 (docs-only) commit, never merged into another — `phase-1-project-scaffold`, `core-domain-database` (Phase 2), `phase-3-auth-vault`, `phase-4-coindcx-integration`, `phase-5-demo-trading-engine` (built on top of phase-4), `phase-6-strategy-signals`, `phase-8-llm-market-intelligence`, and `phase-9-risk-engine`. Full record in `DECISIONS.md` ADR-020/ADR-030/ADR-031.

**This session's own contribution:** merged the two remaining independently-built branches — `phase-9-risk-engine` and `phase-8-llm-market-intelligence` — onto the trunk that a prior session had already consolidated through Phase 8/"Phase 7" Forecasting. Both branches had forked from the trunk right after Phase 6 (Strategy Engine) landed on `main` — before Phases 1/4/5/7 were themselves consolidated — so neither ever saw that later infrastructure. See `DECISIONS.md` ADR-030/ADR-031 for the merge records.

- **Risk, Position Sizing & Capital Management Engine** (`backend/app/{domain/risk.py,risk,api/v1/risk_router.py}`), now merged onto the trunk — a standalone, DB/exchange-independent module built directly on the Strategy Engine's `Signal`/`PositionState` models, implementing: a versioned `RiskConfiguration` bounded by hard platform ceilings that no profile (including AGGRESSIVE) can exceed, a modular position-sizing engine (fixed-capital/%, risk-per-trade, ATR-based, volatility-/confidence-/liquidity-adjusted — always picks the safest candidate), a thread-safe atomic capital reservation ledger, the full non-bypassable risk pipeline (data quality gate, spot-only short protection, exposure/single-asset/correlated-group caps, position-count limits, liquidity/spread/slippage/volatility checks, all 9 circuit breaker types, loss-streak/strategy-health gating, regime- and evidence-based risk multipliers, stop-loss/take-profit/risk-reward validation, order-frequency/cooldown/duplicate-signal protection), timezone-aware daily/weekly loss limits, an account-level drawdown circuit breaker with manual-reset recovery, a server-side kill switch and emergency stop, an in-memory bounded audit event log, and an unauthenticated in-process FastAPI layer mounted at `/api/v1/risk`.
  - **Important:** this module was built under a task-supplied label of "Phase 9," which does **not** match this repo's own `ROADMAP.md` numbering (see `docs/risk-engine.md` §0 and `DECISIONS.md` ADR-030). It functionally corresponds to `ROADMAP.md` Phase 5. It is **not yet unified** with the pre-existing `BasicDemoRiskGate` that actually gates `DemoExecutionEngine`'s order path — `RiskDecision`s from this fuller engine are still not consumed by the Execution Engine. That unification is Decision Pipeline (repo Phase 10) scope.
- **AI Advisory / LLM Market Intelligence Engine** (`backend/app/ai_advisory`, `backend/app/api/v1/ai_router.py`), now merged onto the trunk — a standalone, DB/exchange-independent module implementing: a standardized `DecisionEvidence` packet (reusing real Strategy Engine `Signal`/`MarketRegime` output, with documented placeholders for the Forecast/Portfolio/Risk layers that now exist on the trunk but aren't yet auto-read into evidence construction), an `LLMProvider` abstraction (`OpenRouterProvider` + offline `MockLLMProvider`), versioned prompts with prompt-injection defense, strict-schema `LLMDecisionContext` output with numeric-sanity validation and hallucination defense (`UNKNOWN` over invention), a decision cache/rate-limiter/budget guard, an event-driven trigger system (4 analysis modes, no per-tick calls), evidence-agreement/decision-quality scoring, a configurable Strategy+Forecast+LLM combination policy that never lets an LLM-only opinion trigger a trade (ADR-004), an append-only decision audit trail, post-trade analysis, and an unauthenticated in-process API mounted at `/api/v1/ai`.
  - **Important:** this module was built under a task-supplied label of "Phase 8," which does **not** match this repo's own `ROADMAP.md` numbering (see `docs/llm-architecture.md` §0 and `DECISIONS.md` ADR-031). It functionally corresponds to `ROADMAP.md` Phase 9 (AI Advisory Layer), expanded well beyond that phase's original scope. It is **not yet wired** to the trunk's real Strategy/Forecasting/Risk output — a caller must hand-supply `DecisionEvidence`. That wiring is Decision Pipeline (repo Phase 10) scope.
- 124 Risk Engine tests + 141 AI Advisory tests, merged alongside the trunk's existing 600 (Strategy Engine, exchange/execution/backtesting/forecasting, etc.) — see Testing Status below for the combined total after merge.

With explicit user direction from a prior session to consolidate the (then six) independent branches before starting the forecasting work, and this session's direction to finish that consolidation "so this problem never comes again":

1. **Established a trunk**: `phase-5-demo-trading-engine` (already includes `phase-4-coindcx-integration`) — exchange adapter, market data, execution engine, demo trading, backtesting/replay, DB layer. 337/339 tests passing at this point (2 pre-existing failures, see below).
2. **Merged `phase-1-project-scaffold`** additively: CI/CD (`.github/workflows/ci.yml`), pre-commit hooks, Docker (`infra/docker/{backend,frontend}/Dockerfile`), `docker-compose.yml`/`docker-compose.prod.yml`. Kept the trunk's already-working app code (`main.py`, `config.py`, `db/base.py`, frontend page/layout/package.json) over phase-1's earlier, superseded scaffolding wherever both defined the same file; rewrote CI/compose env vars and script names to match the trunk's actual settings. See `DECISIONS.md` ADR-021/ADR-022.
3. **Merged `phase-6-strategy-signals`**: the real Strategy & Signal Intelligence Engine (5 reference strategies, indicator library, feature pipeline, regime detection, ensemble, filters, its own backtest runner). Kept its `Candle`/`Timeframe` types self-contained at `app/strategies/market_types.py` rather than unifying with `app/domain/market.py` — see `DECISIONS.md` ADR-024 before assuming the two are interchangeable.
4. **Surveyed but did not deep-merge `phase-3-auth-vault` and `core-domain-database`**: both redesigned the entire foundational layer (config/db/auth) independently; neither's content (RBAC, refresh-token rotation, portfolio/risk/notification/audit tables) is required by any session's work so far on this trunk, and force-reconciling two independent schema designs against the trunk's own working, tested `User`/`Account`/`ExchangeCredential` schema and envelope-encryption credential vault risked regressing already-tested code for no functional benefit — the trunk's own foundation is not a stub, it's a separate, proven implementation of the same scope. See `DECISIONS.md` ADR-023. Both branches remain available on `origin/claude/*` as historical reference only.
5. **Stabilized the merged backend**: fixed the only mypy error (an orphaned dead file), fixed all lint issues (including one real bug — a stray `%%` in an f-string), and **found and fixed a genuine pre-existing bug** in `MarketDataService`'s sampling throttle that this file previously mis-attributed to "resource contention flakiness" — it was actually a deterministic bug triggered whenever container uptime is below the configured sample interval (`time.monotonic()`'s reference point is undefined, not epoch-relative). See `DECISIONS.md` ADR-025. **461/461 tests now pass**, up from 337/339 at the trunk baseline.
6. **Built the Phase 8 (repo numbering)/"Phase 7" (external spec) Forecasting layer** on top of the consolidated trunk — see below.
7. **This session: merged `phase-9-risk-engine` and `phase-8-llm-market-intelligence`** onto that trunk — see above and `DECISIONS.md` ADR-030/ADR-031. All nine originally-fragmented phase branches are now on one trunk.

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
- **No full Risk Engine gate on the actual order path** — `RiskEngine` (merged this session) is real but not wired in; `DemoExecutionEngine` still only consults `BasicDemoRiskGate`, which enforces only a Demo Account's own configured limits.
- **No RBAC/MFA/refresh-token rotation** — surveyed on `phase-3-auth-vault`, not merged (ADR-023).
- **No Forward Testing, Decision Pipeline signal aggregation, Portfolio/Analytics service, Notifications, Observability** — all still pending. AI Advisory (merged this session) exists but is not wired into an automated flow — see above.
- **No vectorized backtest mode** — only event-driven (bar-by-bar) backtesting exists, and there are still **two independent backtest runners** (Strategy Engine's own `run_backtest` vs. `app/backtesting/`'s `BacktestRunner`) that are not yet unified — the forecasting layer's incremental-value test uses the Strategy Engine's runner specifically (ADR-026).
- **Docker images not build-verified** — config-validated only (`docker compose config`); no Docker daemon in this session's sandbox.
- **No automated forecast/strategy/risk/AI-advisory-driven demo order placement** — `ForecastAwareStrategy` exists and is tested but isn't wired to `DemoAccountService`; the Risk Engine and AI Advisory layer are likewise not wired in; that's the Decision Pipeline's job (Phase 10, unstarted).

## Next Milestone

All nine originally-fragmented phase branches are now merged onto one trunk. Per `ROADMAP.md`'s dependency ordering, the honest next steps are:
1. **Phase 10 — Decision Pipeline** — the real integration point: wire the Strategy Engine, Forecasting, Risk Engine, and AI Advisory layer together into one automated flow, and make the Risk Engine (not just `BasicDemoRiskGate`) the mandatory gate in front of `DemoAccountService`'s order-placement path.
2. **Finish Phase 1 — RBAC/MFA/refresh-token rotation** — reference designs exist on `phase-3-auth-vault`; still needs a deliberate merge (see `DECISIONS.md` ADR-023 for why it wasn't force-merged).
3. **Unify the two backtest runners** (Strategy Engine's `run_backtest` vs. `app/backtesting/`'s `BacktestRunner`) before Phase 10 needs to reuse either.
4. **Unify the two risk gates** (`BasicDemoRiskGate` vs. the fuller `RiskEngine`) — part of Phase 10 scope, called out separately since it's a hard prerequisite before Phase 12 (Live Trading) can even be considered.

Confirm with the user before choosing which to start.

## Database Status

Alembic migrations `0001`/`0002`/`0003` exist and create the schema through Phase 8's scope (`0003` adds `forecasts`/`forecast_evaluations` — see `DATABASE.md` §3.3). All three verified against sqlite (upgrade/downgrade/upgrade round-trip); none has been run against a real Postgres+TimescaleDB instance (none available in the sandbox).

## API Status

Implemented and documented in `API_REFERENCE.md`: `/auth/*`, `/exchange/*`, `/account/*`, `/market/*`, `/health*`, `/demo/*`, `/backtests`, `/replay/*`, `/strategies`, `/signals/generate`, `/regimes/detect`, `/backtests/run` (the Strategy Engine's own stateless, in-memory endpoints — distinct from the persisted `/backtests` above), `/forecasting/{models,forecast,forecasts/{market},health}`, `/api/v1/risk/*` (config/profile, evaluate, exposure, circuit breakers, emergency stop, kill switch, audit — merged this session, unauthenticated and in-memory; see `docs/risk-engine.md` §11), and `/api/v1/ai/*` (analyze, decisions, budget — merged this session, unauthenticated and in-memory; see `docs/llm-architecture.md` §14).

## Deployment Status

CI (`.github/workflows/ci.yml`), Docker (`infra/docker/`), and `docker-compose.yml`/`docker-compose.prod.yml` now exist (from the consolidated Phase 1 scaffold) but are config-validated, not build-verified — no Docker daemon in this sandbox. Local dev: `backend/requirements-dev.txt` + venv, `npm install` in `frontend/`.

## Testing Status

Backend: 600 pre-merge trunk tests + 124 Risk Engine tests + 141 AI Advisory tests (see `docs/risk-engine.md`/`docs/llm-architecture.md` — including real-thread concurrency tests proving atomic capital reservation, and adversarial prompt-injection tests) — re-run the full suite after this merge and update this line with the actual combined pass count before trusting it. `ruff check`, `black --check`, and `mypy app` were clean pre-merge; re-verify post-merge. Frontend: 16 tests (`vitest`), `next lint`, `tsc --noEmit`, and `next build` all passed pre-merge (neither merged branch touched frontend code). See `TESTING.md` for exact commands.

## Current Blockers

- No Postgres+TimescaleDB instance available in this sandbox to validate migrations against a real hypertable setup.
- No Docker daemon available in this sandbox to build-verify the Docker images/compose stack.
- CoinDCX's live documentation and public API remain unreachable in this session's network environment — the fee schedule used (`app/execution/fees.py`) is a documented placeholder, not a verified CoinDCX rate (`DECISIONS.md` ADR-016).
- Open questions carried over: background job framework (Celery vs Arq), exact signal-aggregation weighting formula for the future Decision Pipeline (note the Strategy-Engine-only ensemble in `app/strategies/ensemble.py` and the AI-Advisory-only `DefaultDecisionPolicy` in `app/ai_advisory/policy.py` are narrower, already-decided mechanisms and do not resolve this), frontend state-management library, production container orchestration target — see `DECISIONS.md` "Open Questions".

## How to Resume

1. Read `CLAUDE.md`, then this file, then `TASKS.md`, then `docs/strategy-engine.md`/`docs/risk-engine.md`/`docs/model-selection.md`/`docs/llm-architecture.md` if touching Strategy, Risk, Forecasting, or AI Advisory.
2. `cd backend && python3 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"` (add `,forecasting` for the optional Chronos-Bolt dependency) then `pytest -q` to confirm the suite passes post-merge.
3. `cd frontend && npm install && npm run build` to confirm the frontend still builds.
4. Confirm scope with the user before starting the next phase — see "Next Milestone" above.
5. Do not assume the Risk Engine (`app/risk/`) is wired as the actual gate in front of demo order placement — `DemoExecutionEngine` still only consults `BasicDemoRiskGate`; see `DECISIONS.md` ADR-030 and `RISK_ENGINE.md`.
6. Do not assume the AI Advisory layer (`app/ai_advisory/`) reflects the trunk's real current market/strategy/risk state — it requires a hand-supplied `DecisionEvidence`; see `DECISIONS.md` ADR-031.
