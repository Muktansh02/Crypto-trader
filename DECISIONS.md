# DECISIONS.md — Architecture Decision Records (ADR)

Log of significant technical/architectural decisions, in short ADR format. Newest first. Add a new entry rather than editing history — if a decision is reversed, record a new ADR that supersedes the old one and mark the old one accordingly.

Format per entry: **Context → Decision → Consequences → Status**.

---

## ADR-013: Two representations for enumerated columns — native ENUM vs. indexed varchar

- **Context:** The domain has ~14 architecturally-fixed enumerations (`trading_mode`, `order_status`, …) and several operationally-open sets (`exchange_name`, `risk_rules.rule_type`, `market_alerts.condition_type`, `candles.interval`) that the architecture explicitly expects to grow (multi-exchange support per ADR-005, new risk rules as the Risk Engine matures).
- **Decision:** Fixed sets use native PostgreSQL `ENUM` columns (DB-level validation, compact storage). Operationally extensible sets use plain indexed `varchar` with an application/DB `CHECK` where a small fixed vocabulary still applies (e.g. `risk_rules.action`). A native enum's Postgres type name is derived once, centrally, from the Python `enum.Enum` class name (`app/db/models/base.py::_pg_enum_name`).
- **Consequences:** Adding a new exchange, risk rule type, or alert condition is a data change, not a migration — matching ADR-005's "adding an exchange must be additive" requirement. Adding a new *fixed* enum value (e.g. a new `OrderStatus`) is intentionally still a migration (`ALTER TYPE ... ADD VALUE`), because that kind of change is architecturally significant enough to warrant review.
- **Bug caught during implementation:** SQLAlchemy's default `Enum` column stores the Python member's *name* (`'DEMO'`), not its `.value` (`'demo'`) — this silently broke every `server_default` and plain string comparison in the codebase before being caught by a failed migration during Phase 2's build. Fixed once, centrally, via `values_callable` in `Base.type_annotation_map` rather than per-column, with a regression test (`test_native_enum_types_use_lowercase_values`) guarding against recurrence.
- **Status:** Accepted.

## ADR-012: `strategy_parameters` is normalized, not a single `jsonb` config blob

- **Context:** `DATABASE.md`'s original Phase-0 draft proposed `strategy_configs.parameters` as one `jsonb` blob per version. Individual parameters (e.g. `rsi_period`) are frequently the unit of change, comparison, and query ("show me every strategy using a 14-period RSI") once tuning/backtesting workflows exist.
- **Decision:** `strategy_parameters` has one row per `(strategy_id, version, param_key)`, with `param_value` as `jsonb` only for the value itself (so a parameter can still hold a list/object when it needs to), plus `param_type` for lightweight type tracking and `is_active` to mark the live version's rows.
- **Consequences:** Individual parameters are indexable and queryable without JSON-path expressions; per-parameter change history survives across versions. Slightly more rows than a blob-per-version design, which is an acceptable tradeoff at expected strategy-parameter cardinality (tens of parameters per strategy, not thousands).
- **Status:** Accepted. Supersedes the `strategy_configs.parameters jsonb` sketch in the Phase-0 `DATABASE.md` draft.

## ADR-011: Native PostgreSQL partitioning as a TimescaleDB stand-in

- **Context:** ADR-006 named PostgreSQL + TimescaleDB for time-series storage (`candles`, `ticks`/`order_book_snapshots`). The TimescaleDB extension is not installed in the environment this phase was built in (self-hosted PostgreSQL 16 without it), and provisioning it is an infrastructure task outside this phase's scope (no CoinDCX integration, no trading logic — Phase 2 is schema/persistence only).
- **Decision:** Implement `candles`/`order_book_snapshots` as native PostgreSQL declarative `RANGE` partitioning on `time` (monthly partitions + a `DEFAULT` catch-all), rather than blocking the schema on TimescaleDB availability or falling back to an unpartitioned table.
- **Consequences:** Same query-pruning and retention-drop (`DROP TABLE partition` instead of a row-by-row `DELETE`) benefits as a hypertable, with two costs: partitions are provisioned explicitly (a migration today; an operational job is a tracked Phase 3 task) rather than automatically, and continuous aggregates (multi-timeframe candle rollups, `ARCHITECTURE.md` §6) are not available until the extension is added. All reads/writes go through `CandleRepository`/`OrderBookSnapshotRepository`, never raw partition names, so converting to a real hypertable later (`SELECT create_hypertable(..., migrate_data => true)`) requires no application code change.
- **Status:** Accepted, interim. Revisit once TimescaleDB is provisioned (tracked in `PROJECT_CONTEXT.md` blockers).

## ADR-010: `wallets` and `test_runs` unify Demo/Live and Backtest/Forward-Test into one physical table each

- **Context:** The Phase 2 task brief listed "Demo Wallet" / "Live Wallet" and "Backtests" / "Forward Tests" as four separate entities. Both pairs are structurally identical (same columns) and differ only by a mode/type discriminator — and ADR-002 already established that Backtest/Forward-Test/Live share one execution pipeline, differing only in the execution adapter.
- **Decision:** `wallets` has a `wallet_type` column (`demo`/`live`) instead of two tables; `test_runs` has a `run_type` column (`backtest`/`forward_test`) instead of two tables.
- **Consequences:** Avoids duplicated schema that would drift over time (a column added to "Demo Wallet" but forgotten on "Live Wallet"), and matches the platform's existing "one pipeline, different target" philosophy (ADR-002) rather than contradicting it. A query across both types (e.g. "total balance across demo and live") is a single `GROUP BY wallet_type`, not a `UNION`. The conceptual entities the task brief named are preserved as *values*, not tables — documented explicitly here and in `DATABASE.md` §3 so a future reader doesn't "fix" this into two tables and reintroduce the drift risk.
- **Status:** Accepted.

## ADR-009: Backtests and Forward Tests share `test_runs`

- **Context:** See ADR-010 above — this entry exists separately because the *reasoning* (shared pipeline per ADR-002) is architectural, while ADR-010 documents the *schema* decision covering both `wallets` and `test_runs` together.
- **Decision:** One table, `run_type` discriminator (`backtest`/`forward_test`), `status` lifecycle (`queued → running → completed`/`failed`/`cancelled`), and a `data_start_at`/`data_end_at` window that's required for backtests (enforced in `TestRunCreate`, not a DB `CHECK`, since a forward-test legitimately has neither) but optional in the type.
- **Consequences:** `PerformanceMetric` rows attach to either a `TradingSession` (live) or a `TestRun` (backtest/forward-test) via an exclusive-or FK pair (`CHECK num_nonnulls(...) = 1`), so the exact same metric-computation code path serves all three modes — directly realizing `ARCHITECTURE.md` §15's "apples-to-apples comparable" requirement at the schema level, not just in application code.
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
| TimescaleDB provisioning | Phase 3 (Market Data & Storage) | Not installed in the Phase 2 build environment; `candles`/`order_book_snapshots` use native PostgreSQL partitioning as an interim (ADR-011). Needs to be resolved before Phase 3 implements continuous aggregates and retention policies, which assume the extension. |
