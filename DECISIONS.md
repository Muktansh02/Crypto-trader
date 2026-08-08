# DECISIONS.md — Architecture Decision Records (ADR)

Log of significant technical/architectural decisions, in short ADR format. Newest first. Add a new entry rather than editing history — if a decision is reversed, record a new ADR that supersedes the old one and mark the old one accordingly.

Format per entry: **Context → Decision → Consequences → Status**.

---

## ADR-010: Risk, Position Sizing & Capital Management Engine built standalone, ahead of Phases 1–4/6

- **Context:** A task requested implementing a "Phase 9 — Risk, Position Sizing & Capital Management Engine" with a scope (capital reservation, position sizing, exposure/drawdown/daily-loss circuit breakers, emergency stop, kill switch, risk profiles, audit logging) that corresponds to this repository's own `ROADMAP.md` Phase 5 ("Risk Engine"), not its Phase 9 ("AI Advisory Layer"). At the time, only Phase 0 (planning docs) and the standalone Strategy & Signal Intelligence Engine (ADR-009, functionally Phase 4) were complete — Phases 1–3 (Foundations, Exchange Integration, Market Data) and Phase 6 (Execution Engine) still did not exist, and `CLAUDE.md` §7 states phases must not start before their dependencies are done.
- **Decision:** Build the engine as a self-contained Python package (`backend/app/{domain/risk.py,risk}`) with **no database, no auth, no exchange adapter, and no order-placement capability** — it consumes the *existing* Strategy Engine's `Signal`/`PositionState` domain models directly (per the task's own "reuse existing components" instruction) and returns a `RiskDecision` for a future Execution Engine to consume, nothing more. `LIVE_TRADING_ENABLED = False` / `DEMO_ONLY = True` are hardcoded, defensively re-checked constants. A lightweight, scope-limited in-memory bookkeeping layer (`RiskEngineState`) stands in for the not-yet-built Portfolio Service (Phase 13) purely for risk-gating purposes — explicitly documented as not a general portfolio store. An unauthenticated in-process API layer was added so the engine is genuinely exercisable end-to-end, mirroring the Strategy Engine's own API scope. See `docs/risk-engine.md` §0 for the full accounting.
- **Consequences:** The engine is real, tested (123 new tests: unit/integration/security, including real-thread concurrency tests proving atomic capital reservation, and the CRITICAL tests named explicitly in the task spec — capital safety, drawdown, daily loss, stop-loss-required, live-safety), and reusable once Phases 1–4/6/13 land — its `RiskConfiguration` versioning scheme, capital ledger, and pipeline ordering are designed to be adopted (backed by real persistence/data) rather than replaced. But it must not be mistaken for a working Phase 5 in `ROADMAP.md`/`TASKS.md` terms: that phase entry stays `[ ]` until DB-backed configuration, auth, and a real Portfolio Service exist. Any session picking this up next should re-read `docs/risk-engine.md` §0 before assuming more is done than actually is.
- **Status:** Accepted.

## ADR-009: Strategy & Signal Intelligence Engine built standalone, ahead of Phases 1–3

- **Context:** A task requested implementing a "Phase 6 — Strategy & Signal Intelligence Engine" with a scope (modular strategy framework, feature pipeline, regime detection, 5 reference strategies, ensemble aggregation, signal filters, backtest integration) that corresponds to this repository's own `ROADMAP.md` Phase 4 (plus slices of Phases 7/10/13), not its Phase 6. At the time, only Phase 0 (planning docs) was complete — Phases 1–3 (Foundations, Exchange Integration, Market Data) did not exist, and `CLAUDE.md` §7 states phases must not start before their dependencies are done.
- **Decision:** Build the engine as a self-contained Python package (`backend/app/{domain,strategies,api}`) with **no database, no exchange adapter, no auth, and no live data feed** — it consumes `MarketDataWindow`/candles handed to it directly and returns `Signal`s, nothing more. A lightweight, scope-limited backtest runner and an unauthenticated in-process API layer were added so the engine is genuinely exercisable end-to-end, but both are explicitly documented as not the real Phase 6 (Execution/Demo) or Phase 7 (Backtesting Engine) deliverables. See `docs/strategy-engine.md` §0 for the full accounting.
- **Consequences:** The engine is real, tested (122 tests: unit/integration/security, including automated look-ahead and safety checks) and reusable once Phases 1–3, 5, 7, and 10 land — its domain models, no-look-ahead windowing, and cost-aware backtest loop are designed to be adopted rather than replaced. But it must not be mistaken for a working Phase 4 in `ROADMAP.md`/`TASKS.md` terms: those phase entries stay `[ ]` until real market-data ingestion, DB-backed strategy configuration, and exchange integration exist. Any session picking this up next should re-read `docs/strategy-engine.md` §0 before assuming more is done than actually is.
- **Status:** Accepted.

## ADR-008: Frontend framework — React + Next.js + TypeScript

- **Context:** Need a dashboard covering trading blotters, portfolio views, strategy config, backtest UI, and real-time updates. Team familiarity and ecosystem maturity for charting/real-time UI matter.
- **Decision:** React with Next.js (TypeScript, strict mode), TailwindCSS for styling.
- **Consequences:** Strong ecosystem for charting (TradingView lightweight-charts, Recharts) and WebSocket integration. Next.js gives routing/SSR flexibility if a marketing/docs surface is added later. Requires a Node.js build toolchain in CI/deploy.
- **Status:** Accepted.

## ADR-007: Backend framework — Python + FastAPI

- **Context:** Need async-friendly REST + WebSocket APIs, strong typing, and a good fit with the Python-heavy data/ML ecosystem (pandas, PyTorch, scikit-learn) used by Forecasting and Backtesting.
- **Decision:** Python 3.12+, FastAPI, Pydantic v2 for schemas/validation, SQLAlchemy 2.0 (async) + Alembic for persistence.
- **Consequences:** Single language across API, data pipeline, ML inference, and background jobs simplifies tooling and hiring. FastAPI's native async support fits WebSocket-heavy real-time requirements. Type-checking (`mypy`) becomes important given Python's dynamic typing.
- **Status:** Accepted.

## ADR-006: Storage — PostgreSQL + TimescaleDB, Redis

- **Context:** Need reliable relational storage (users, strategies, orders, trades) and efficient time-series storage (ticks, OHLCV) plus caching/pub-sub/queueing.
- **Decision:** PostgreSQL 16 as the primary relational store, with the TimescaleDB extension for hypertables on market-data tables. Redis 7 for caching, pub/sub, and background-job queueing.
- **Consequences:** One relational engine to operate (Timescale is a Postgres extension, not a separate DB to manage), avoiding a bespoke time-series DB dependency while still getting hypertable performance. Redis adds an operational dependency but is standard and low-overhead.
- **Status:** Accepted.

## ADR-005: Exchange abstraction pattern

- **Context:** Platform must support CoinDCX initially but allow future exchanges without touching core trading logic.
- **Decision:** Define `IExchangeAdapter` as a Python Protocol/ABC with a fixed method contract (balances, ticker, orderbook, OHLCV, order placement/cancel/status, market-data and account-update subscriptions) operating exclusively on shared, exchange-neutral domain models. Concrete adapters live under `exchanges/<name>/` and are resolved via a factory/registry keyed by exchange name from configuration.
- **Consequences:** Adding an exchange is additive (new adapter + registration), never a change to strategy/risk/execution/decision code. Requires discipline to keep exchange-specific quirks (rate limits, payload shapes, error codes) fully contained inside the adapter.
- **Status:** Accepted.

## ADR-004: Decision Pipeline never lets a single source trigger a trade

- **Context:** The project's core requirement: trading decisions must never rely on a single LLM (or any single) signal source.
- **Decision:** All trade intent is formed by a Signal Aggregator combining Strategy Engine signals, Forecasting Engine output, and an optional AI Advisory (Claude) opinion into a single scored `TradeDecision`, which then passes through a mandatory, non-bypassable Risk Engine gate before reaching the Execution Engine. The Risk Engine can only veto/downsize, never upgrade, a decision.
- **Consequences:** No code path may call `place_order` except the Execution Engine, and the Execution Engine only accepts Risk-Engine-approved decisions. This is enforced architecturally (module boundaries), not just by convention, and should be enforced by review/lint checks once implementation begins.
- **Status:** Accepted.

## ADR-003: Claude is advisory-only, optional, and asynchronous

- **Context:** LLM calls introduce latency, cost, and non-determinism. The project explicitly forbids LLM-only trading decisions.
- **Decision:** The AI Advisory Layer produces a structured `AdvisoryOpinion` (stance, confidence, rationale) from a fixed, well-defined prompt template — not open-ended chat. It is invoked asynchronously, cached, rate-limited, and is one weighted input to the Signal Aggregator (ADR-004). It is fully disableable per strategy (`advisory_enabled: false`), and the platform must be able to trade with it off.
- **Consequences:** A Claude outage/latency spike/cost spike never blocks or degrades core trading. Requires a defined advisory timeout and a documented default weight low enough that a single bad advisory opinion cannot dominate the aggregated decision.
- **Status:** Accepted.

## ADR-002: Backtesting, Forward Testing, and Live Trading share one pipeline

- **Context:** Divergence between backtest logic and live logic is a classic source of strategies that "work" in backtest but fail live (or vice versa).
- **Decision:** Backtesting, Forward Testing, and Live Trading all run through the identical Strategy Engine, Forecasting Engine, Decision Pipeline, and Risk Engine code. Only the Execution component differs: `SimulatedExecutionAdapter` (Backtest/Forward-Test) vs. `LiveExecutionAdapter` (Live), both implementing the same execution interface.
- **Consequences:** Guarantees like-for-like comparability of performance metrics across modes and eliminates an entire class of "backtest-only bugs." Requires the simulated adapter to model fills/slippage/fees realistically enough to be trustworthy — this is itself a design/validation responsibility, not an afterthought.
- **Status:** Accepted.

## ADR-001: Documentation-first project governance

- **Context:** This is a long-term, production-grade project explicitly requiring clean architecture over speed, with a mandate that every feature ship with logging, tests, and documentation, and that future Claude sessions be able to resume work correctly.
- **Decision:** Establish the full documentation suite (`CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `TASKS.md`, `CHANGELOG.md`, `README.md`, `DECISIONS.md`, `ROADMAP.md`, `SECURITY.md`, `RISK_ENGINE.md`, `API_REFERENCE.md`, `DATABASE.md`, `DEPLOYMENT.md`, `TESTING.md`, `CONTRIBUTING.md`) before any application code, and require every future change to update the relevant docs in the same commit as the code.
- **Consequences:** Slower start, but any future session (or engineer) can resume work correctly without re-deriving context, and architectural drift is caught early because docs are treated as binding, not aspirational.
- **Status:** Accepted.

---

## Open Questions (not yet decided — resolve before the phase that needs them)

| Question | Needed by | Notes |
|---|---|---|
| Background job framework: Celery vs Arq | Phase 1 | Arq is lighter-weight and asyncio-native (fits FastAPI's async style); Celery has a larger ecosystem and more mature scheduling/monitoring tooling. Leaning Arq pending a spike. |
| Model registry approach for Forecasting | Phase 8 | MLflow vs. a simpler home-grown versioned-artifact-in-object-storage approach. Leaning toward starting simple (versioned S3/MinIO paths + metadata table) and introducing MLflow only if model iteration velocity demands it. |
| Exact signal-aggregation weighting formula | Phase 10 | Needs a dedicated design spike with worked examples before implementation; must be config-driven, not hardcoded. |
| Frontend state-management library | Phase 14 | Candidates: React Query (server state) + Zustand (client state) vs. Redux Toolkit. Leaning React Query + Zustand for simplicity given mostly server-driven state. |
| Production container orchestration target | Phase 18 | Kubernetes vs. a managed container platform (e.g., ECS/Fargate, Cloud Run). Depends on team ops expertise and budget at that time; deferred deliberately. |
