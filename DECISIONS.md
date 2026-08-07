# DECISIONS.md — Architecture Decision Records (ADR)

Log of significant technical/architectural decisions, in short ADR format. Newest first. Add a new entry rather than editing history — if a decision is reversed, record a new ADR that supersedes the old one and mark the old one accordingly.

Format per entry: **Context → Decision → Consequences → Status**.

---

## ADR-019: Asset holdings live only in `Position`/`demo_positions` — no separate balances table

- **Context:** The task spec's DB entity list names both `DemoWallet` and `DemoAsset` as separate concepts. For a spot-only platform, "how much BTC does this account hold" is exactly what a `Position.quantity` already represents — a second `demo_asset_balances` table would just be the same number stored twice, with the two guaranteed to drift the first time one write path is updated and the other forgotten.
- **Decision:** `DemoWallet`/`demo_wallets` holds base-currency cash only (`available_balance`, `locked_balance`, running `realized_pnl_total`/`fees_paid_total`). Asset quantities are read exclusively from `Position`/`demo_positions`. The API's "positions" endpoint is the asset-balances view.
- **Consequences:** One fewer table, one fewer place to keep in sync, and it is structurally impossible for a position and its "balance" to disagree. If margin/short support is added later (explicitly out of scope — spot-only per task spec), this will need revisiting since a short position's "balance" semantics differ from spot holdings.
- **Status:** Accepted.

## ADR-018: Order-quantity reservation model (prevents double-spend across concurrent open orders)

- **Context:** Task spec §"Concurrency": "Two orders cannot incorrectly spend the same balance." An OPEN limit/stop/take-profit/trailing-stop order that hasn't filled yet still represents committed intent — if its cash (buy side) or asset quantity (sell side) isn't reserved, a second order placed before the first fills could spend the same funds twice.
- **Decision:** `DemoExecutionEngine` reserves the full remaining quantity's cash (buy side, valued at the order's limit/stop price or a live reference price) or asset quantity (sell side, exact units — no valuation ambiguity) the moment an order transitions to OPEN (`VirtualLedger.lock_cash`/`lock_asset`), and releases exactly the reserved-per-unit amount as each fill consumes it (`_release_reservation`), or the full remainder on cancel/expire. `locked_asset_quantities` is *not* persisted as its own column — it's reconstructed on load by summing `requested_quantity - filled_quantity` across that account's currently OPEN/PARTIALLY_FILLED SELL orders (`app/db/demo_repository.py::_locked_asset_quantities`), so it can never drift from the orders that created it.
- **Consequences:** `VirtualLedger.available_balance` is always the true spendable amount, not `portfolio cash minus nothing`. A buy limit order reserved at its limit price and filled at a better (lower) price correctly nets the price-improvement back to available balance (unlock reserved-at-limit, then debit actual). Cost: every order placement/fill/cancel touches the ledger's lock/unlock methods, which must be called in the right order (unlock before debit) — covered by `tests/unit/test_demo_engine.py`'s reservation-specific assertions.
- **Status:** Accepted.

## ADR-017: Synthetic order-book liquidity from candle volume (backtest/replay fallback)

- **Context:** Task spec §"Market Order Simulation": "Where sufficient order-book data exists, simulate execution against the order book. If order-book data is unavailable, use a documented fallback model." Only OHLCV is stored historically (`DATABASE.md` §4 — `order_book_snapshots` only retains 30 days of *sampled* current-state snapshots, never a full historical L2 order book), so backtesting/replay has no real depth data to walk.
- **Decision:** `app/execution/market_simulator.py::synthetic_levels_from_candle` derives liquidity from a candle's `volume`: a configurable `participation_rate` (default 10%) of the bar's volume is assumed tradeable, spread evenly across `num_tiers` (default 5) price levels dispersed between the bar's close and its high (buys) or low (sells). This is explicitly labeled a documented approximation, not a claim about real historical depth.
- **Consequences:** Backtests get realistic partial-fill/price-impact behavior instead of "infinite liquidity at the last price," without pretending to reconstruct data that was never recorded. Both `participation_rate` and `num_tiers` are configurable per replay/backtest so results can be sensitivity-tested. A future phase with access to real historical L2 data (if CoinDCX ever exposes it) can swap this fallback for a real `OrderBookLiquiditySource` without changing any caller.
- **Status:** Accepted.

## ADR-016: Placeholder fee schedule, not an assumed CoinDCX rate

- **Context:** Task spec §"Fees": "The exact CoinDCX fee schedule should be configurable and documented rather than assumed." CoinDCX's documentation site remains unreachable in this session's network environment (same constraint as ADR-009), and re-attempting a live fee-schedule fetch was out of scope for a phase about simulation *architecture*.
- **Decision:** `app/execution/fees.py::DEFAULT_PLACEHOLDER_FEE_RATE` is a generic 0.10%/0.10% maker/taker spot rate, explicitly documented in the module docstring as a placeholder, not CoinDCX's actual published schedule. `FeeSchedule` supports overrides per exchange/market/account/strategy so a real rate can be substituted without code changes once verified.
- **Consequences:** Demo P&L numbers are directionally realistic but must not be quoted as "what you'd actually pay on CoinDCX" until an operator verifies and configures the real schedule. Tracked here rather than silently assumed, per the project's "document every assumption" rule for this phase.
- **Status:** Accepted (interim, pending live CoinDCX fee-schedule verification).

## ADR-015: External task numbering vs. this repo's `ROADMAP.md` numbering — this phase

- **Context:** The task that produced this phase's work was labeled "Phase 5: Demo Trading Engine + Market Replay + Backtesting Foundation" by the external task spec issuing it. This repo's own `ROADMAP.md` numbers Phase 5 as the **Risk Engine** and Phase 6 as **Execution Engine & Demo Trading** (Phase 7 is Backtesting) — the same external-vs-repo numbering mismatch already documented in ADR-011 for the prior session (there, external "Phase 4" mapped onto repo Phases 2+3).
- **Decision:** This session's work implements repo `ROADMAP.md` Phase 6 (Execution Engine & Demo Trading) and Phase 7 (Backtesting Foundation) in full, plus *only the integration-boundary interfaces* for repo Phase 4 (Strategy Engine — `app/strategies/interface.py`) and repo Phase 5 (Risk Engine — `app/risk/interface.py`, `BasicDemoRiskGate`), exactly matching the external spec's own explicit instruction not to build a full strategy or risk engine yet ("Create the infrastructure that future strategies will plug into" / "Only create the integration boundary"). `BasicDemoRiskGate` enforces only account-level configured limits (max position size, max open positions, available balance) — it is **not** `RISK_ENGINE.md`'s mandatory multi-mode Risk Engine (position-sizing formulas, exposure caps, drawdown circuit breakers, kill switch), which remains repo Phase 5, unstarted.
- **Consequences:** `ROADMAP.md`/`TASKS.md` are updated to mark repo Phase 6 and Phase 7 complete, with repo Phase 4 and Phase 5 still explicitly pending (only their integration boundaries exist). A future session implementing the real Risk Engine (repo Phase 5) should replace `BasicDemoRiskGate` — or add it as one more input alongside a proper `RiskEngine` — without changing `DemoExecutionEngine`'s `RiskGate` protocol contract.
- **Status:** Accepted.

## ADR-014: Frontend pinned to Next.js 14.2.35 (latest patched 14.x), not Next 16

- **Context:** During Phase 4 frontend scaffolding, `npm audit` flagged that Next.js 14.2.15 (the initially-pinned version) has known CVEs, fixed only in Next.js 16.x. Next 16 requires React 19 and carries App Router / Server Actions behavioral changes that could not be safely verified against this small Phase 4 UI within the scope of this session.
- **Decision:** Pin to `next@14.2.35` — the latest published patch on the 14.x line (`next-14` dist-tag) — which resolves the CVEs that have 14.x backports, and keeps React 18 compatibility with no App Router API changes. `npm audit` still reports remaining Next.js advisories that only have a 16.x fix; these are believed lower-severity for this app's exposure (no self-hosted Image Optimizer use, no Server Actions, no i18n middleware) but are not eliminated.
- **Consequences:** A follow-up upgrade to Next 15/16 + React 19 is required before this frontend should be considered hardened for production exposure — tracked in `TASKS.md` backlog and `SECURITY.md` known issues. Do not silently bump past 14.x without re-verifying the App Router pages and `layout.tsx`/`page.tsx` conventions still hold.
- **Status:** Accepted (interim).

## ADR-013: Order-book WebSocket updates are always treated as full snapshots

- **Context:** CoinDCX's official documentation source reachable in this environment (`github.com/coindcx-official/rest-api`) has no WebSocket/Socket.IO section at all (confirmed via its `includes:` manifest, which only lists `errors` and `hft`), and no other reachable source yielded a confirmed incremental order-book delta protocol (event names, sequencing) for CoinDCX's live stream — see ADR-009.
- **Decision:** `CoinDCXWebSocketManager` treats every inbound order-book push as a complete snapshot (`OrderBookStateManager.apply_snapshot`), never as a partial delta, regardless of the CoinDCX event name it arrived on. `OrderBookStateManager.apply_update` (incremental-delta handling: sequence-gap detection, duplicate/stale rejection, partial-level merge) is fully implemented and unit-tested, but is not invoked from the WebSocket manager in this phase.
- **Consequences:** Safe by construction — the platform can never silently drift into a wrong order-book state from a misunderstood delta format. Trade-off: more re-processing per message than a true incremental feed would need (each push re-applies the whole book), which is an acceptable cost at this phase's scale. Switching to incremental mode later is a one-line change in `websocket.py`'s `_handle_event` once the real delta protocol is confirmed against live docs — `apply_update`'s test coverage already backs it.
- **Status:** Accepted (interim, pending live CoinDCX WebSocket doc access).

## ADR-012: Market-data sampling & retention policy

- **Context:** Task spec explicitly warns against "enormous unnecessary database writes" for high-frequency market data (ticks, order-book updates), while still requiring persisted history for analytics/backtesting later phases.
- **Decision:**
  - **Candles**: persisted as received — already the intended storage granularity, one row per (exchange, symbol, interval, time).
  - **Trades**: persisted per print (not sampled), deduplicated on `(exchange, symbol, trade_id)`; bounded by a 90-day TimescaleDB retention policy (`market_trades`).
  - **Ticker**: the authoritative "current" value lives in Redis (`services/cache.py`), refreshed on every update; a DB row (`ticker_snapshots`) is written at most once per `ticker_sample_interval_seconds` (default 5s) per symbol — a 30-day retention policy applies.
  - **Order book**: `OrderBookStateManager`'s in-memory state is updated on every message (required for correctness — staleness/gap detection needs every message), but a DB snapshot (`order_book_snapshots`, top-N levels as JSON) is persisted at most once per `orderbook_sample_interval_seconds` (default 5s) per symbol; 30-day retention.
  - **Connection events**: append-only, 180-day retention.
  - All retention policies are TimescaleDB `add_retention_policy` calls in migration `0001`, silently skipped when the TimescaleDB extension isn't installed (e.g., local sqlite/plain-Postgres dev).
- **Consequences:** Bounds both write volume and storage growth without losing the data that later phases (Backtesting, Analytics) actually need (candles + deduplicated trades). Ticker/order-book history is intentionally lossy (sampled) — acceptable since Redis serves the real-time "current value" use case those tables aren't meant to duplicate.
- **Status:** Accepted.

## ADR-011: Minimal Phase-1-subset `users`/`accounts` schema bundled into Phase 4

- **Context:** This session found that despite `ROADMAP.md` listing Phases 1 (Foundations) through 3 (Market Data & Storage) as prerequisites for CoinDCX integration, **no application code existed at all** prior to this session — only the Phase 0 planning/documentation suite was committed. Phase 4 (per the external task's own numbering, which maps onto this repo's Phase 2 + Phase 3) cannot function without *some* auth and persistence layer to gate the API and own encrypted credentials.
- **Decision:** Implement only the minimal slice of the full Phase 1 design needed here: `users` (email + password hash, no MFA/roles columns), `accounts` (exchange-scoped, one row per user+exchange), and `exchange_credentials` (envelope-encrypted). A working JWT access/refresh issuance exists (`POST /auth/register`, `POST /auth/login`) but there is **no RBAC** (`admin`/`trader`/`viewer` from `DATABASE.md` §3 `roles`/`user_roles`), **no MFA**, and **no refresh-token rotation/revocation table** — every authenticated user currently has implicit `trader`-equivalent access to their own account's exchange endpoints.
- **Consequences:** The full Phase 1 Foundations scope (RBAC, MFA, refresh-token revocation, CI/CD, docker-compose) remains **not done** and should not be assumed complete by a future session just because `users`/`accounts`/JWT exist. `TASKS.md` Phase 1 checklist is intentionally left showing only the items this session actually completed, not checked off wholesale.
- **Status:** Accepted (interim — full Phase 1 Foundations is still open work).

## ADR-010: Dev/test auto-schema-creation in `main.py` lifespan, production uses Alembic explicitly

- **Context:** `DEPLOYMENT.md` §2 already specifies "migrations run automatically on API startup in dev." Implementing this literally (and consistently for the test suite, which spins up throwaway sqlite databases per test run) avoids needing a separate migration-runner step for local/test use, while a real deployment must never silently auto-migrate.
- **Decision:** `app/main.py`'s lifespan calls `Base.metadata.create_all` against the configured database when `settings.auto_create_schema` (default `True`) is set **and** `settings.environment != "production"`. Production deployments must run `alembic upgrade head` explicitly as a deploy step; the auto-create path is hard-disabled there regardless of the flag.
- **Consequences:** Zero-friction local dev and test runs (including the FastAPI `TestClient`-based integration tests, which construct a fresh app/engine per test and need schema present on that same event loop — see `tests/integration/test_api_auth_and_exchange.py`). Alembic migration `0001` remains the source of truth for the real schema (including TimescaleDB hypertable/retention setup, which `metadata.create_all` cannot express) and must be kept in sync with `app/db/models.py` by hand.
- **Status:** Accepted.

## ADR-009: CoinDCX documentation access limitation and mitigation

- **Context:** This session's network egress policy blocks `docs.coindcx.com` and `coindcx.com` outright (`EGRESS_BLOCKED`), so the "use current official CoinDCX documentation" instruction could not be satisfied by fetching CoinDCX's own docs site directly.
- **Decision:** Used `github.com/coindcx-official/rest-api` (CoinDCX's own documentation *source repository*, reachable — its rendered form is `docs.coindcx.com`) as the source of truth for REST: endpoint paths, field names, and the HMAC-SHA256 auth scheme were pulled from `source/index.html.md` and cross-checked against its `includes:` manifest. This confirmed, among other things, that `trade_history`'s `"s"` field is the market/pair symbol (not trade side, which is not documented at all — the adapter derives a best-effort side annotation from the `"m"` maker flag instead, explicitly non-authoritative). The same repository's `includes:` manifest (`errors`, `hft` only) confirms it has **no WebSocket/Socket.IO documentation section**; several third-party example repos were checked and none exposed a confirmed current channel/event-name protocol either. WebSocket constants (`app/exchanges/coindcx/constants.py::WS_EVENT_*`, channel-naming helpers) are therefore last-known-good/best-effort, not doc-verified — see ADR-013 for how the WebSocket manager compensates architecturally.
- **Consequences:** REST integration (`app/exchanges/coindcx/client.py`, `normalize.py`, `provider.py`) is doc-verified and should be trustworthy. WebSocket integration is defensively coded (unrecognized event/channel shapes are quarantined via `messages_dropped`, never crash the connection) and isolated entirely behind `constants.py` so it is a single-file fix once live WebSocket docs are reachable. Future sessions: re-verify `constants.py`'s WS section against `docs.coindcx.com` the moment it's reachable, before relying on real-time streams in production.
- **Status:** Accepted (interim, pending doc access).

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
