# ARCHITECTURE.md — AI Algorithmic Crypto Trading Platform

Status: **Exchange Integration Layer (§5), Market Data (§6), a self-contained Strategy Engine (§7), a self-contained Forecasting Engine (§8), a self-contained AI Advisory Layer (§9.4), a self-contained Risk Engine (§10), Execution Engine (§11, Demo mode only), Backtesting Engine (§12), and the Research & Evaluation Laboratory (§12a) implemented** — see `PROJECT_CONTEXT.md` for the full current-state snapshot and `backend/app/{strategies,forecasting,ai_advisory,risk,execution,portfolio,backtesting,research}/` for the actual code. Full Decision Pipeline (§9) signal aggregation remains design-only beyond a thin integration-boundary interface (`backend/app/decision_pipeline` does not yet exist) — see `DECISIONS.md` ADR-015/ADR-019/ADR-030/ADR-031/ADR-032 for the repo-vs-external phase numbering this maps to, and ADR-024/ADR-026 for how the Strategy Engine and Forecasting Engine were each built as self-contained, DB/exchange-independent modules ahead of the Decision Pipeline that will eventually wire them together (the Research Lab, §12a, wires them together too, but only for research/simulation, not as a substitute for the Decision Pipeline). This document is the single source of truth for system design. Any implementation work in later phases must conform to this architecture, or must update this document first via a recorded decision in `DECISIONS.md`.

---

## 1. Design Principles

1. **Exchange-agnostic core.** No module outside `exchanges/` may import or depend on a specific exchange SDK/API. All exchange interaction happens through the `IExchangeAdapter` interface (see §5). Adding a new exchange must never require changes to strategy, risk, execution, forecasting, or decision-pipeline code.
2. **No single point of trading authority.** No individual component (indicator, model, strategy, or LLM) is permitted to issue a trade unilaterally. All trade decisions flow through the Decision Pipeline (§9), which aggregates multiple independent signal sources and always applies the Risk Engine (§10) as a final, non-bypassable gate.
3. **Claude is advisory, not authoritative.** The AI Advisory Layer (§9.4) produces a qualitative opinion and confidence annotation. It is one weighted input into the Decision Pipeline, never a direct order trigger, and the system must be able to run with it disabled.
4. **Determinism and auditability.** Every trading decision must be reproducible and explainable after the fact: which signals fired, their weights, the risk checks applied, and the final action taken must be persisted (see `DATABASE.md` §Decision Audit Log).
5. **Fail safe, not fail open.** Any uncertainty, missing data, timeout, or risk-limit breach must default to "no trade" / "flatten exposure," never to a best-effort guess.
6. **Separation of Demo, Forward Test, and Live modes.** These are execution *targets* behind the same interfaces, selected by configuration — not forked code paths. A strategy that runs in Demo must be able to run in Live unmodified.
7. **Modularity over cleverness.** Each module has one responsibility, a documented interface, and is independently testable. Cross-module communication happens through well-defined domain models (Pydantic schemas) and internal events, not shared mutable state.

---

## 2. System Context (C4 Level 1)

```
                        +----------------------+
                        |        User          |
                        | (Trader / Admin)      |
                        +----------+-----------+
                                   |
                                   | HTTPS / WSS
                                   v
                        +----------------------+
                        |   Web Frontend        |
                        |  (React/Next.js SPA)  |
                        +----------+-----------+
                                   |
                                   | REST + WebSocket (JWT auth)
                                   v
                        +----------------------+
                        |     Backend API        |
                        |     (FastAPI)          |
                        +----------+-----------+
                                   |
              +--------------------+--------------------+
              |                    |                     |
              v                    v                     v
     +----------------+  +------------------+   +------------------+
     |  PostgreSQL /   |  |   Redis          |   |  Object Storage   |
     |  TimescaleDB    |  |  (cache/queue)   |   |  (models/reports) |
     +----------------+  +------------------+   +------------------+
                                   |
                                   v
                        +----------------------+
                        | Exchange Adapter Layer|
                        +----------+-----------+
                                   |
                                   v
                        +----------------------+
                        |      CoinDCX API       |
                        | (REST + WebSocket)     |
                        +----------------------+
```

External systems: CoinDCX (initial exchange), Anthropic Claude API (optional advisory), SMTP/webhook providers (notifications), Prometheus/Grafana (observability, self-hosted).

---

## 3. Container View (C4 Level 2)

| Container | Responsibility | Primary Tech |
|---|---|---|
| Web Frontend | Dashboards, strategy config UI, backtest UI, portfolio/risk views | React + TypeScript, Next.js, TailwindCSS |
| Backend API | Auth, REST/WebSocket endpoints, request orchestration | Python 3.12, FastAPI, Pydantic v2 |
| Market Data Service | Ingests live/historical market data, normalizes, persists | Python, asyncio, exchange adapters |
| Strategy Engine | Evaluates deterministic strategies + technical indicators | Python, pandas/numpy/ta-lib-equivalent |
| Forecasting Service | Runs pre-trained forecasting models, versioned via model registry | Python, PyTorch/scikit-learn, MLflow (later phase) |
| AI Advisory Service | Calls Claude API for qualitative market analysis, caches/rate-limits | Python, Anthropic SDK |
| Decision Pipeline | Aggregates all signals into a single scored decision | Python (in-process library, called by Execution/Backtesting) |
| Risk Engine | Position sizing, exposure limits, circuit breakers | Python (in-process library) |
| Execution Engine (OMS) | Places/cancels/tracks orders via exchange adapters, idempotency | Python, asyncio |
| Portfolio Service | Tracks positions, balances, PnL | Python, PostgreSQL |
| Backtesting Engine | Replays historical data through the same pipeline | Python, pandas, vectorized + event-driven modes |
| Forward-Test Runner | Continuously runs a strategy against live data in paper mode | Python, scheduler (Celery/Arq) |
| Analytics Service | Computes performance metrics, generates reports | Python, pandas |
| Notification Service | Emits alerts (email/webhook/push) | Python, Celery/Arq |
| Database | Persists relational + time-series data | PostgreSQL 16 + TimescaleDB extension |
| Cache/Queue | Caching, pub/sub, background job queue | Redis 7 |
| Object Storage | Stores trained model artifacts, generated reports | S3-compatible (MinIO for self-hosted, S3 in cloud) |

Each container above maps to a Python package under `backend/app/` (see `CLAUDE.md` §Folder Structure) in later implementation phases; the Frontend is a separate deployable.

---

## 4. Backend

- **Framework:** FastAPI (async), served via Uvicorn/Gunicorn workers.
- **Layering (per module):** `api/` (HTTP/WS routers, thin) → `services/` (use-case orchestration) → `domain/` (entities, business rules) → `repositories/` (persistence, hides SQLAlchemy) → `adapters/` (external systems: exchanges, Claude, notification providers).
- **Dependency direction:** `api → services → domain ← repositories`. Domain layer has zero framework/DB imports (plain Python + Pydantic), so business rules are unit-testable without a database.
- **Config:** `pydantic-settings`, environment-variable driven, per-environment `.env` files (never committed — see `SECURITY.md`), validated at startup.
- **Background work:** Celery or Arq (decision pending in `DECISIONS.md`) for scheduled jobs — market data backfill, forward-testing loop, forecasting model inference, notification dispatch.
- **Real-time:** WebSocket endpoints for live price ticks, order/position updates, and decision-pipeline events to the frontend.

## 5. Exchange Integration Layer

Core abstraction: `IExchangeAdapter` (Python `Protocol`/ABC), defined once in `backend/app/exchanges/base.py`. Minimum contract:

- `get_account_balance() -> AccountBalance`
- `get_ticker(symbol) -> Ticker`
- `get_orderbook(symbol, depth) -> OrderBook`
- `get_ohlcv(symbol, interval, start, end) -> list[Candle]`
- `place_order(order: OrderRequest) -> OrderResult`
- `cancel_order(order_id) -> bool`
- `get_order_status(order_id) -> OrderStatus`
- `subscribe_market_data(symbols, callback) -> Subscription` (WebSocket streaming)
- `subscribe_account_updates(callback) -> Subscription`

All request/response types are exchange-neutral domain models (`OrderRequest`, `Ticker`, `Candle`, etc.), defined once in `backend/app/domain/market.py` and `backend/app/domain/trading.py`. Each adapter translates between exchange-native payloads and these shared models — translation logic never leaks upstream.

**CoinDCX Adapter** (`backend/app/exchanges/coindcx/`) is the first and, for the initial release, only concrete implementation. It handles CoinDCX-specific auth (HMAC signing), REST rate limits, WebSocket reconnection/backoff, and error-code mapping to a shared `ExchangeError` hierarchy. **Implemented** (Phase 2/3 session) — read-only surface only (markets, ticker, candles, order book, trades, account info, balances, connection status); no order-placement method exists on `ExchangeProvider` at all. See `DECISIONS.md` ADR-009 for the CoinDCX-documentation-access caveat affecting the WebSocket layer specifically.

**Adding a new exchange** (future work) means: implement `IExchangeAdapter`, register it in the adapter factory/registry keyed by exchange name, add exchange-specific config schema. No other module changes.

An `ExchangeAdapterFactory` resolves the active adapter(s) from configuration at runtime, so a user/account can be bound to a specific exchange without conditional logic scattered through the codebase.

## 6. Market Data

- **Ingestion:** Live ticks/orderbook via CoinDCX WebSocket; historical OHLCV backfill via REST, on a schedule and on-demand for backtesting.
- **Normalization:** All incoming data converted to the shared `Candle`/`Ticker`/`Trade` domain models before persistence — currency pairs, timestamps (UTC, epoch ms), and precision are normalized at the adapter boundary.
- **Storage:** TimescaleDB hypertables for OHLCV and tick data (efficient time-range queries, retention policies, continuous aggregates for multi-timeframe candles). Redis for hot/last-value caching (current ticker, orderbook snapshot).
- **Consistency:** A single "market data service" owns writes; all other services read via repository interfaces, never touching exchange APIs directly for data already ingested.

**Implemented** (`backend/app/services/market_data_service.py`, `historical_downloader.py`, `orderbook_manager.py`, `market_health.py`): candles persisted as received; trades persisted per print (deduplicated) with a 90-day retention policy; ticker/order-book sampled to bounded DB write rates with Redis serving the real "current value" (see `DECISIONS.md` ADR-012 for the full sampling/retention design). The historical downloader supports backfill/incremental/scheduled/manual modes, all independently resumable via `ingestion_status`.

## 7. Strategy Engine

- Strategies are pluggable classes implementing a shared `IStrategy` interface: given a market-data window + indicator set, produce a `StrategySignal` (`BUY`/`SELL`/`HOLD`, strength 0–1, rationale).
- **Technical indicators** are computed via a shared indicator library (moving averages, RSI, MACD, Bollinger Bands, ATR, volume profile, etc.), cached per timeframe to avoid recomputation across strategies.
- Strategies are configuration-driven (parameters stored in DB, versioned) so the same code can back multiple tuned strategy instances.
- Strategies never place orders directly — they only emit `StrategySignal`s consumed by the Decision Pipeline.

**Implementation status:** a self-contained, DB/exchange-independent implementation of this section exists at `backend/app/{domain,strategies,api}` — `IStrategy`, the indicator library, 5 reference strategies, regime detection, signal ensemble/filters, and a scope-limited backtest runner. It does not yet have DB-backed config storage (in-memory `StrategyConfig` only) or per-timeframe caching across strategy instances. Full detail: `docs/strategy-engine.md`. This does not change the phase dependency ordering in `ROADMAP.md` — Phases 1–3 are still prerequisites for wiring this into a running system.

## 8. Forecasting Engine

- Houses **pre-trained** forecasting models (e.g., gradient-boosted trees or sequence models such as LSTM/Temporal Fusion Transformer) that output a directional/price forecast with a confidence interval over a defined horizon.
- Model lifecycle: training happens offline (research environment, not the production request path); production only loads versioned, validated artifacts from object storage via a model registry.
- Inference is served through a `ForecastingService` with a stable interface (`predict(symbol, horizon) -> Forecast`) so the model implementation (library, architecture) can change without touching callers.
- Forecast output is one more signal into the Decision Pipeline — it is never treated as ground truth.

**Implementation status:** a self-contained, DB/exchange-independent implementation exists at `backend/app/forecasting/`. It deliberately diverges from the sketch above in two ways, both intentional per the task that authorized this work (see `DECISIONS.md` ADR-026/ADR-027):
- **No training-from-scratch, no model registry.** The task explicitly forbade training a model from scratch. Instead the engine wraps a pre-trained, zero-shot foundation model (**`amazon/chronos-bolt-small`**, Apache-2.0, CPU-capable) loaded lazily from Hugging Face Hub at first use — see `docs/model-selection.md` for the full model-selection rationale, alternatives considered (Chronos-2, TimesFM, Lag-Llama, TimeGPT), and licensing/hardware notes. There is no offline training pipeline or object-storage artifact registry; `ForecastModelRegistry` (`backend/app/forecasting/registry.py`) is a lazy, in-process singleton keyed by `model_id`, not a versioned-artifact store.
- **Richer interface than a single `predict()` call.** Models implement the `ForecastModel` ABC (`backend/app/forecasting/interface.py`): `initialize` / `validate_input` / `prepare_input` / `forecast` / `estimate_uncertainty` / `health_check` / `metadata` / `shutdown`, so leakage protection, input validation, health tracking, and resource lifecycle are all explicit and swappable independently of the underlying model. `ForecastingService` (`backend/app/forecasting/service.py`) orchestrates this behind a stable `generate_forecast(...)` entry point, runs blocking model calls off the event loop via `asyncio.to_thread` + a timeout, and persists results (`ForecastRecord`/`ForecastEvaluation`, `backend/app/forecasting/storage.py`) without storing raw tensors.

Other implemented pieces not in the original sketch: deterministic baselines (naive/drift/moving-average/SES) that every model is compared against (`baselines.py`), a `Forecast` schema that never conflates point prediction, prediction interval, uncertainty, and direction probability (`schema.py`), look-ahead/leakage protection built on the Strategy Engine's `MarketDataWindow` (`market_data_adapter.py`, §7), a PASS/REJECT/NEUTRAL `ForecastFilter` that can only downgrade a strategy signal toward `HOLD` and never originates or upgrades a trade (`filter.py`, `trading_evaluation.py`), and a security-boundary guard (`security_guard.py`) enforced by `tests/security/test_forecasting_isolation.py` proving the package cannot import exchange/execution/credential/live-trading code. Not yet implemented: GPU-accelerated or multi-model ensembling, a model registry with versioned artifact storage, and wiring into the (not-yet-built) Decision Pipeline of §9 — the Forecasting Engine currently exposes forecasts via its own API (`GET/POST /api/v1/forecasting/...`) and dashboard page, consumed directly rather than through a signal aggregator.

## 9. Decision Pipeline

The Decision Pipeline is the single place where trade intent is formed. It is a pure orchestration layer with no side effects beyond producing a `TradeDecision` and its audit record.

### 9.1 Inputs
- One or more `StrategySignal`s (Technical/Strategy Engine, §7)
- Zero or more `Forecast`s (Forecasting Engine, §8)
- Zero or one `AdvisoryOpinion` (AI Advisory Layer, §9.4) — optional, disabled by default in Live mode until explicitly enabled per strategy
- Current `Portfolio` state and `RiskProfile` (Risk Engine, §10)

### 9.2 Aggregation
A configurable **Signal Aggregator** combines inputs using an explicit, documented weighting/voting scheme (initial default: weighted score with per-source configurable weights; the exact formula is a `DECISIONS.md` entry, not hardcoded folklore).

**Implementation status:** implemented as `app.decision_pipeline.pipeline.DecisionPipeline`, which reuses `app.ai_advisory.policy.DefaultDecisionPolicy` as the aggregator rather than building a new numeric-weight formula — a deliberate decision, see `DECISIONS.md` ADR-032. It outputs a `TradeDecision` (`app.decision_pipeline.models.TradeDecision`): action, approved size (from the Risk Engine, §9.3), and the full contributing chain (strategy signal, forecast, AI decision, policy outcome, risk decision) — for auditability. See `docs/autonomous-demo.md` §3.

### 9.3 Risk Gate (non-bypassable)
Every `TradeDecision`, regardless of confidence, passes through the Risk Engine before reaching the Execution Engine. The Risk Engine can only downgrade or veto a decision, never upgrade one.

**Implementation status:** the real `RiskEngine` (§10) is called by `DecisionPipeline` upstream of `DemoAccountService.place_order()` — genuinely non-bypassable for any order the Autonomous Demo Trading Orchestrator (§9.6) originates. It is not yet unified with `BasicDemoRiskGate`, the separate, narrower gate `DemoExecutionEngine` runs internally for any order placed through it directly (e.g. manually via the Demo Trading API) — see `DECISIONS.md` ADR-033.

### 9.4 AI Advisory Layer (Claude)
- Invoked asynchronously and independently of the core deterministic pipeline so a Claude outage or latency spike never blocks trading.
- Produces a structured `AdvisoryOpinion` (stance, confidence, rationale text) from a well-defined prompt over market context — not free-form chat.
- Responses are cached per symbol/timeframe/window to control cost and avoid redundant calls.
- Configurable per strategy: `advisory_enabled: bool`, `advisory_weight: float`. Default weight is low; a strategy can disable it entirely and remain fully functional.
- All prompts and responses are logged for auditability, with secrets/PII excluded from what is sent to the API.

**Implementation status:** a self-contained module implementing the mechanisms in this section exists at `backend/app/ai_advisory` (plus `backend/app/api/v1/ai_router.py`, mounted at `/api/v1/ai`) — a standardized `DecisionEvidence` packet (reusing real Strategy Engine `Signal`/`MarketRegime` output), a provider-agnostic `LLMProvider` abstraction (default: OpenRouter, configurable `FAST_MODEL`/`DEEP_MODEL` routing — not hardcoded to Claude specifically, though Claude models are the current defaults; see `docs/llm-model-selection.md`), versioned prompts with prompt-injection defense, strict-schema `LLMDecisionContext` output with numeric-sanity validation, a decision cache/rate-limiter/budget guard, an event-driven trigger system (so calls are not made on every tick), and an append-only decision audit trail. `DecisionPipeline` (§9.2) can now auto-assemble real `DecisionEvidence` from live signal/forecast/portfolio/risk data for a bot that has AI Advisory enabled — an improvement over requiring a hand-supplied packet — though no bot enables it by default (`ai_engine=None` unless explicitly injected, see `docs/autonomous-demo.md` §6). It still has no DB-backed persistence and no auth. Full detail: `docs/llm-architecture.md`; merge record: `DECISIONS.md` ADR-031.

### 9.5 Output
`TradeDecision` records are persisted immutably (append-only Decision Audit Log) whether or not they result in an order, so every "why did/didn't we trade" question is answerable from data.

**Implementation status:** implemented — every `DecisionPipeline.evaluate()` call, whatever the outcome, is persisted as one `ExecutionEvent` row (`event_type="decision_pipeline_evaluated"`, reusing the existing table rather than adding a new one) with `TradeDecision.to_audit_payload()` as the JSON payload. Queryable via `GET /api/v1/orchestrator/bots/{id}/decisions`. See `docs/autonomous-demo.md` §3.

### 9.6 Autonomous Demo Trading Orchestrator (`ROADMAP.md` Phase 10, this session)

Beyond the Decision Pipeline itself (§9.1–9.5), a continuous, DEMO-ONLY scheduling layer drives it from live (polled) market data: `app.orchestrator.trading_orchestrator.TradingOrchestrator` polls candles per configured market/timeframe, evaluates the Decision Pipeline on each newly-closed candle, runs a separate deterministic (never LLM-gated) position-monitor loop for stop-loss/take-profit/trailing-stop, and a reconciliation loop that halts new trades on internal-consistency mismatch. An explicit `BotState` machine and a triple-layered DEMO-ONLY guard (`assert_demo_only()`, independent of `Settings.live_trading_enabled` and the Risk Engine's own `LIVE_TRADING_ENABLED` check) back it. Control API at `/api/v1/orchestrator/bots`. See `docs/autonomous-demo.md` for the full design, and its §16 for what was deliberately not built (frontend dashboard, WebSocket push, multi-bot supervisor beyond a per-process registry, external alerting, and more).

## 10. Risk Engine

Deterministic, config-driven, and always in the critical path (see `RISK_ENGINE.md` for full detail). Responsibilities:
- Per-trade position sizing (fixed-fractional / volatility-adjusted).
- Portfolio-level exposure caps (per asset, per strategy, total).
- Max daily loss / drawdown circuit breaker (auto-flatten and disable trading on breach).
- Stop-loss / take-profit enforcement and trailing-stop management.
- Mandatory kill switch (manual and automatic) that halts all new order placement platform-wide.
- Separate, independently configurable risk limits for Demo, Forward-Test, and Live modes — Live is never permitted looser limits than Forward-Test used to validate the strategy.

**Implemented so far — two separate, not-yet-unified gates:**
1. `backend/app/risk/interface.py` defines `RiskDecision` (APPROVED/REDUCED/REJECTED, one-directional authority — never upgrades a request) and the `RiskGate` protocol every order passes through in `DemoExecutionEngine`. `BasicDemoRiskGate` is the only concrete implementation: it enforces a Demo Account's own configured limits (max position size %, max open positions, max capital deployed %, available balance/asset quantity) — **not** the full policy above (no position-sizing formula, no drawdown circuit breaker, no kill switch). See `DECISIONS.md` ADR-019.
2. A separate, fuller `RiskEngine` at `backend/app/risk/pipeline.py` (plus `backend/app/domain/risk.py`), mounted at `/api/v1/risk` (`backend/app/api/v1/risk_router.py`) — position sizing (fixed-capital/%, risk-per-trade, ATR-based, volatility-/confidence-/liquidity-adjusted), capital reservation (atomic, race-free), exposure/single-asset/correlated-group caps, daily/weekly loss limits with tz-aware reset, drawdown circuit breaker with manual-reset recovery, all nine circuit breaker types, emergency stop, and a server-side kill switch. It does not yet have DB-backed configuration storage (in-memory `RiskConfiguration` singleton only), auth, or a real Portfolio Service to read exposure/PnL from, and it is **not yet wired in front of `DemoExecutionEngine`** — `BasicDemoRiskGate` (item 1) is still the gate that actually runs on the demo order path. Unifying the two into one mandatory gate is Decision Pipeline (repo Phase 10) scope. Full detail: `docs/risk-engine.md`.

## 11. Execution Engine

- Order Management System responsible for translating an approved `TradeDecision` into exchange orders via the Exchange Adapter Layer.
- Idempotent order submission (client order IDs), retry with backoff on transient errors, reconciliation loop against exchange order state.
- Mode-aware: `DEMO` (simulated fills against live market data, no exchange calls that place real orders), `FORWARD_TEST` (same as Demo but running unattended/continuously against a candidate strategy), `LIVE` (real orders via CoinDCX).
- Partial fills, cancellations, and exchange-side rejections are modeled explicitly and surfaced to Portfolio and Notification services.

**Implemented (Demo mode only — `backend/app/execution/`):** `ExecutionEngine` ABC + `DemoExecutionEngine` (fully implemented) + `LiveExecutionEngine` (permanently disabled stub, `live_engine.py` — raises unconditionally, no exchange-client reference anywhere in the module, proven by `tests/security/test_no_live_execution.py`). `DemoExecutionEngine` composes: `state_machine.py` (order lifecycle, CREATED→...→terminal, invalid transitions rejected), `market_simulator.py` (order-book-walk or synthetic-candle-volume market/limit fills, spread/mid capture, partial fills), `stops.py` (stop-loss/take-profit fixed-price/fixed-%/ATR, trailing-stop that never retreats), `fees.py` + `slippage.py` (configurable, documented placeholder defaults — ADR-016/ADR-020), `latency.py`. Order-quantity reservation (`VirtualLedger.lock_cash`/`lock_asset`) prevents double-spend across concurrently open orders (ADR-018). `FORWARD_TEST`/`LIVE` modes and idempotent-submission/reconciliation against a *real* exchange remain unimplemented — Demo mode never calls an exchange adapter at all.

### 11.1 Live Order Flow & Safety Gate (target design — not yet implemented)

The following sequence is the target design for how a `TradeDecision` reaches a real CoinDCX order once Live mode is enabled (`ROADMAP.md` Phase 12). **No part of this flow exists in the codebase today.** `LiveExecutionEngine` is a permanently-disabled stub (§11 above), `Settings.live_trading_enabled` is hard-clamped `False` in code — not just config, see `CLAUDE.md` §9 "Known Issues" — and there is no reconciliation-triggered halt anywhere in the codebase. This subsection records the design so a future Phase 12 session implements against an agreed shape rather than inventing one ad hoc; it does not authorize starting that work now (see `CLAUDE.md` §7 item 3 and item 7).

```
REAL-TIME MARKET DATA
        │
        ▼
DECISION PIPELINE (§9)
        │
   ┌────┴────┐
   ▼         ▼
AI/LLM    Risk Engine
ADVISORY    (§10)
   │         │
   └────┬────┘
        ▼
  TRADE PROPOSAL
        │
        ▼
 LIVE SAFETY GATE
  │    │    │
  │    │    └── Kill switch
  │    └─────── Capital limit
  └──────────── Daily loss limit
        │
   ┌────┴────┐
   ▼         ▼
BLOCKED   APPROVED
             │
             ▼
      CoinDCX Adapter
             │
             ▼
        REAL ORDER
             │
             ▼
      RECONCILIATION
        │        │
        ▼        ▼
  CoinDCX state  Local state
        │        │
        └───┬────┘
             ▼
        MISMATCH?
             │
             ▼
      HALT TRADING
```

Mapping onto existing/target modules, so this diagram doesn't float free of the rest of the document:
- **Decision Pipeline** — §9 above; aggregates Strategy/Forecast/AI-Advisory signals into a `TradeDecision`. Not yet built (`backend/app/decision_pipeline` does not exist).
- **AI/LLM Advisory** and **Risk Engine** as two of the Decision Pipeline's inputs — §9.4 and §10 respectively. Both exist today as standalone, independently-reachable modules (`/api/v1/ai`, `/api/v1/risk`) but are not yet wired into a Decision Pipeline or into each other — see §9.4's and §10's own "Implementation status" notes.
- **Trade Proposal** — the `TradeDecision` described in §9.5, prior to any Live-specific authorization check.
- **Live Safety Gate** — a Live-mode-specific check, downstream of (not a replacement for) the Risk Engine gate in §9.3/§10. Kill switch, capital limit, and daily loss limit already exist as circuit breakers inside the Risk Engine implementation (§10 item 2, `backend/app/risk/pipeline.py`/`state.py`). Whether "Live Safety Gate" ends up as a thin final re-check ahead of order submission or is folded entirely into the existing Risk Engine gate is an open question left for the `DECISIONS.md` entry that authorizes Phase 12 — this diagram deliberately does not prejudge it.
- **CoinDCX Adapter → Real Order** — the live order-placement path. `IExchangeAdapter`/`CoinDCXProvider` (§5) currently expose no order-placement method at all, and `LiveExecutionEngine` (§11) is a permanently-disabled stub by design — both are intentional safety gaps, not oversights.
- **Reconciliation → Mismatch? → Halt Trading** — extends the drift-detection reconciliation already described in §14 (Portfolio Management) with an explicit automatic-halt-on-mismatch policy. Neither the automatic halt nor the Portfolio Service itself exist in the codebase yet (see `CLAUDE.md` §3 "Explicitly NOT done").

## 12. Backtesting Engine

- Replays historical market data through the *same* Strategy Engine, Forecasting Engine (using point-in-time model versions, no look-ahead), Decision Pipeline, and Risk Engine as live trading — the only swapped component is the Execution Engine, replaced with a `SimulatedExecutionAdapter` that models fills, slippage, and fees.
- Supports vectorized backtests for fast iteration and event-driven backtests for realistic order-by-order simulation.
- Enforces no-look-ahead-bias by construction (data access is windowed by simulation clock, not full-series indexing).
- Produces the same Analytics/Performance report format used for Forward-Test and Live, so results are directly comparable across modes.

**Implemented (`backend/app/backtesting/`):** `MarketReplayEngine` (single-symbol, deterministic, event-driven — `window()` is the only look-ahead-safe candle-history accessor, `step()` advances exactly one bar, `speed` only paces `run_paced()`'s sleep and never changes outputs) reused identically by `BacktestRunner` (fast, unattended, `speed="max"` equivalent) and the live-facing Market Replay API (`/api/v1/replay/*`, paced by repeated `advance()` calls). Both drive the exact same `DemoExecutionEngine` used for live Demo Trading — no separate `SimulatedExecutionAdapter` exists because Demo mode already *is* simulated. `metrics.py` computes the standard performance suite, labeling a metric `None` (with a `warnings` entry) rather than fabricating it when the sample size is insufficient. Reproducibility metadata (`dataset_id`/version, strategy/config/fee/slippage/execution-model/software versions, timestamp) is captured per run and persisted on `backtests`. No Strategy Engine exists yet, so a backtest's `on_bar` hook defaults to `None` — a backtest run today validates the execution/portfolio/metrics machinery against real historical candles, not a trading strategy's edge.

## 12a. Research & Evaluation Laboratory ✅ IMPLEMENTED (external task label "Phase 12" — see `DECISIONS.md` ADR-032, ADR-035, `docs/research-lab.md`)

Does not map onto any single phase in §2's numbering above; it is a cross-cutting research capability answering "what actually improves the trading system," not a new trading-system component. Implemented in `backend/app/research/`, `backend/app/api/v1/research_routes.py` mounted at `/api/v1/research` via the standard `api_router`, `backend/app/research/cli.py`, `experiments/*.yaml`, `frontend/src/app/research/`:

- Reuses every component above rather than duplicating any of it: the Backtesting Engine's (§12) `BacktestRunner`/execution machinery, the Strategy Engine (§7), the Forecasting Engine (§8, via `ForecastAwareStrategy`), the AI Advisory Layer (§9.4, via `LLMIntelligenceEngine`/`DefaultDecisionPolicy`, offline `MockLLMProvider` by default), the Risk Engine (§10, the full `RiskEngine` for one ablation variant, `BasicDemoRiskGate` for every variant regardless as defense in depth), and, once §13/§13a below exist, real `ForwardTestSession`/`ReadinessEvidence` rows as an additional evidence source rather than only a walk-forward proxy.
- An ablation ladder (A baseline → B strategy → C strategy+forecast → D strategy+LLM → E strategy+forecast+LLM → F full-risk-controlled) run over identical historical data, chronological train/validation/test splitting, expanding/rolling walk-forward evaluation, Monte Carlo/bootstrap uncertainty estimation, parameter sensitivity with a `FRAGILE_PARAMETER_REGION` flag, and a research-warnings engine (survivorship bias, insufficient sample, overfitting, profit concentration, multiple testing, backtest/forward divergence, `LOW_INCREMENTAL_VALUE`, `REGRESSION` — never hidden).
- No look-ahead is enforced at three independent layers (structural `MarketDataWindow` validation, `MarketReplayEngine.window()`'s access pattern, and an explicit regression test injecting future data and proving earlier decisions are unaffected) — see `docs/research-lab.md` §3.
- A DB-backed experiment registry (immutable-once-started config, reproducibility fingerprint), a `StrategyCandidate` state machine (`RESEARCH → CANDIDATE → REVIEW_REQUIRED → REJECTED | APPROVED_FOR_DEMO → DEPRECATED`) requiring an explicit authenticated human approval call before anything can reach `APPROVED_FOR_DEMO` — no experiment, ranking, or scheduled job can set that status itself — and a report generator (JSON/CSV/HTML) with an explicit language-discipline guard against overclaiming ("predicts the market", "guaranteed profit", "LLM caused X% improvement", etc.; see `backend/app/research/security_guard.py`/`report.py`).
- Feeds evidence *into* the Readiness Engine (§13a) — ablation results, baseline comparisons, parameter robustness, and LLM incremental-value/cost findings — without itself gating or auto-promoting anything; the only path from a research result to `demo` eligibility is Research → `StrategyCandidate` → human review → explicit approval → versioned demo configuration.

**Not implemented**: object storage for reports (stored inline in Postgres); an async job queue for experiment runs (synchronous, matching the existing `POST /api/v1/backtests` convention); a true risk-of-ruin Monte Carlo beyond the documented trade-sequence-resampling approximation. Full detail: `docs/research-lab.md`.

## 13. Forward Testing ✅ IMPLEMENTED (`ROADMAP.md` Phase 11 — see `docs/forward-testing.md`)

- Automated, continuous paper-trading validation of a candidate strategy against live (real-time-polled) market data — `ForwardTestRunner` (`backend/app/forward_testing/`), reusing the *unmodified* Decision Pipeline (§9) + Risk Engine (§10); execution is simulated via the same `DemoExecutionEngine`/`DemoAccountService` Backtesting/Demo Trading already use (this repo did not build a separate `SimulatedExecutionAdapter` class — `DemoExecutionEngine` already *is* that adapter across all three modes, per ADR-002).
- Sessions (`ForwardTestSession`) are DB-persisted and restart-recoverable — the one durability gap the earlier Autonomous Demo Trading Orchestrator (§9) had.
- Feeds a Readiness Engine (§13a, new this session) real evidence: rolling performance metrics, reconciliation health, drift state, execution reliability. **A configurable promotion-policy workflow turning that evidence into an automated "Live-eligible" decision is not yet built** — the Readiness Engine surfaces gate-by-gate evidence (never a fabricated aggregate PASS), left for a deliberate future decision rather than an automated one; see `docs/forward-testing.md` §16.

## 13a. Readiness Engine ✅ IMPLEMENTED (new this session — see `DECISIONS.md` ADR-034)

- `backend/app/readiness/` — evaluates real evidence from a `ForwardTestSession` (`ForwardTestEvidenceProvider`) against 11 gates (sample size, risk violations, operational/execution reliability, recovery, model health, drift, performance stability, regime coverage, cost, and an overall "has this test actually run" gate).
- Every gate result is one of `PASS`/`WATCH`/`FAIL`/`INSUFFICIENT_EVIDENCE`, with mandatory provenance (source, source ID, timestamp, configuration version, calculation method) — a gate with no underlying evidence returns `INSUFFICIENT_EVIDENCE`, never a default `PASS`.
- Did not exist anywhere in this codebase before this session, despite being assumed pre-existing by the task that produced Forward Testing — see `DECISIONS.md` ADR-034 for the discrepancy and why it was built here rather than assumed away.

## 14. Portfolio Management

- Tracks holdings, cash/stablecoin balances, open positions, realized/unrealized PnL, and historical equity curve per account and per strategy.
- Reconciles internal state against exchange-reported balances on a schedule to detect drift.
- Provides the data backbone for Analytics and the frontend Portfolio dashboard.

## 15. Analytics

- Computes standard performance metrics: total return, CAGR, Sharpe/Sortino ratio, max drawdown, win rate, profit factor, average trade duration, exposure time.
- Same computation code path is used for Backtest, Forward-Test, and Live results, so a strategy's paper and live performance are apples-to-apples comparable.
- Exposes results via API for the dashboard and as exportable reports (CSV/PDF, later phase).

## 16. Dashboard (Frontend)

- React + TypeScript SPA (Next.js) served separately from the API.
- Key views: Live/Demo trading blotter, Portfolio & PnL, Strategy configuration & lifecycle (Draft → Backtest → Forward-Test → Live), Backtest runner & results, Risk configuration & circuit-breaker status, Decision Audit explorer (why a trade did/didn't happen), Alerts/notifications center.
- Talks to the Backend API exclusively via versioned REST endpoints and a single authenticated WebSocket channel for real-time updates — no direct DB or exchange access from the frontend.
- Component library and state management approach to be finalized in a `DECISIONS.md` entry before frontend implementation begins.

## 17. Authentication & Authorization

- JWT-based session auth (short-lived access token + refresh token), password hashing via Argon2/bcrypt.
- Role-Based Access Control: `admin`, `trader`, `viewer` roles at minimum, enforced at the API layer.
- Exchange API keys are stored encrypted at rest (envelope encryption; see `SECURITY.md`), scoped per user account, never logged or returned in API responses.
- MFA (TOTP) planned for accounts enabled for Live trading, enforced before Live mode can be toggled on.

## 18. Deployment

- **Dev:** `docker-compose` bringing up API, frontend, PostgreSQL/TimescaleDB, Redis, and (optionally) MinIO for local object storage.
- **CI:** GitHub Actions — lint, type-check, unit/integration tests, dependency/secret scan, build images, on every PR.
- **Production-demo (implemented, external task label "Phase 12" — see DECISIONS.md ADR-032):** `docker-compose.prod.yml` overlay (non-root, read-only-root-filesystem containers with `tmpfs` for writable paths), a fail-fast startup sequence (`app/main.py`'s lifespan: validate config → connect DB with retry → migrate → wire services → start the heartbeat watchdog), and an `app/ops/` reliability layer — `SystemStateService` (NORMAL/DEGRADED/HALTED/MAINTENANCE, gates new demo-order placement), a DB-persisted heartbeat, a generic supervised-restart watchdog, and an alerting abstraction (dashboard-logged + optional webhook). No orchestration platform beyond `docker-compose` is wired up — see `docs/production-demo-deployment.md` for the free-tier hosting analysis and what was/wasn't actually deployed.
- **Prod (target, later phase — real-money, gated behind `ROADMAP.md` Phase 12+):** Containerized services on Kubernetes (or a managed container platform), with separate deployments per service where it earns its keep (API, background workers, forward-test runner), horizontal scaling on the stateless API tier, managed PostgreSQL/Timescale and Redis.
- Full detail in `DEPLOYMENT.md`, `docs/production-demo-deployment.md`, `docs/disaster-recovery.md`, `docs/operations-runbook.md`.

## 19. Security

- Defense in depth: input validation at API boundary, parameterized queries only (SQLAlchemy ORM, no raw string SQL), secrets never in source control, least-privilege DB roles, encrypted exchange credentials, audit logging of all trading and configuration-changing actions, rate limiting on public endpoints (`app/core/rate_limit.py`), security response headers (`app/core/security_headers.py`), fail-fast startup validation refusing to boot with placeholder secrets/wildcard CORS/sqlite outside dev/test (`Settings.validate_startup_or_raise`).
- Full detail in `SECURITY.md`.

## 20. Future Scaling

- **Multi-exchange:** already designed for via the adapter pattern (§5); adding an exchange is additive.
- **Multi-user/multi-tenant:** domain models and DB schema are account-scoped from day one, even though the initial release may target a single operator, to avoid a costly later migration.
- **Horizontal scaling:** stateless API/worker processes behind a load balancer; market data ingestion and forward-test runners are designed as independently scalable background services, not tied to API process lifecycle.
- **Model scaling:** forecasting inference isolated behind `ForecastingService` so it can move to a dedicated GPU-backed service later without touching callers.
- **Event-driven evolution:** internal domain events (order filled, risk breach, decision made) are structured today so a message bus (e.g., Redis Streams → Kafka later) can be introduced without redesigning producers/consumers.

---

## References
- `PROJECT_CONTEXT.md` — current status snapshot
- `RISK_ENGINE.md` — full risk engine specification
- `DATABASE.md` — schema design
- `API_REFERENCE.md` — endpoint catalog (populated as endpoints are built)
- `DEPLOYMENT.md` — environment and infra detail
- `SECURITY.md` — security controls and threat model
- `DECISIONS.md` — architecture decision records
