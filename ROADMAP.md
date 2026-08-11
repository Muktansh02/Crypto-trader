# ROADMAP.md — Phased Delivery Plan

Each phase lists Objectives, Deliverables, Dependencies, Acceptance Criteria, and an Estimated Effort (rough sizing in engineer-weeks for a single senior full-stack engineer working solo; parallelizable across specialists as the team grows). Phases are intentionally sequential where risk demands it (e.g., Risk Engine before Live Trading) and can overlap where independent (e.g., Frontend Dashboard can start once core APIs stabilize, in parallel with Forecasting).

**This summary line predates several sessions' worth of work and is stale — see `PROJECT_CONTEXT.md` for the authoritative current-state snapshot and `CLAUDE.md` §3 for the phase-by-phase status.** As of the session that added Phase 10: Phases 0, 2, 3, 4, 6, 7, 8, and 10 are done (Phase 4/5's original "integration-boundary only" scope described below has since been superseded by real implementations — see `DECISIONS.md` ADR-020 onward). Phase 1 remains partially complete (RBAC/MFA/refresh-rotation still open). Phase 5 (Risk Engine) is real and now genuinely gates Decision-Pipeline-originated orders, but is not yet unified with `BasicDemoRiskGate` (ADR-033) or DB-backed. Phase 9 (AI Advisory) is real but not DB-backed/authenticated and not enabled by default in the orchestrator. Phases 11–19 are pending and unstarted. See `DECISIONS.md` ADR-009 through ADR-033 for the full decision history.

---

## Phase 0 — Planning & Architecture ✅ COMPLETE

- **Objectives:** Produce a complete, reviewable software architecture and documentation suite before any code is written.
- **Deliverables:** `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `TASKS.md`, `CHANGELOG.md`, `README.md`, `DECISIONS.md`, `ROADMAP.md`, `SECURITY.md`, `RISK_ENGINE.md`, `API_REFERENCE.md`, `DATABASE.md`, `DEPLOYMENT.md`, `TESTING.md`, `CONTRIBUTING.md`.
- **Dependencies:** None.
- **Acceptance Criteria:** All 15 documents exist, are internally consistent, and are committed to `main`/feature branch. No application code included.
- **Estimated Effort:** 1 week.

---

## Phase 1 — Foundations ⚠️ PARTIALLY COMPLETE (CI/CD & docker-compose merged from `phase-1-project-scaffold` — see `DECISIONS.md` ADR-020/ADR-021)

- **Objectives:** Stand up the repository skeleton, developer tooling, and the base infrastructure every later phase depends on.
- **Deliverables:**
  - [x] Backend/frontend folder scaffolding matching `CLAUDE.md` §6.
  - [x] `docker-compose` dev environment (API, frontend, PostgreSQL+TimescaleDB, Redis) — `docker-compose.yml` + `docker-compose.prod.yml` overlay. Config-validated (`docker compose config`), **not build-verified** — no Docker daemon in this session's sandbox.
  - [x] CI pipeline (GitHub Actions) — `.github/workflows/ci.yml`: backend lint/type-check/test, frontend lint/type-check/test/build, Docker image build validation.
  - [x] Configuration/secrets management (`pydantic-settings`, `.env.example`, secrets never committed).
  - [x] Base database schema + Alembic migrations for `users`, `accounts` — **minimal subset, no `roles`/`user_roles` table** (see `DECISIONS.md` ADR-011). A fuller schema (portfolio/risk/notifications/analytics/audit/journal/watchlist/ai/system) exists independently on the `core-domain-database` branch but was not merged — see `DECISIONS.md` ADR-023.
  - [~] Authentication skeleton: JWT issuance done (register/login), Argon2id password hashing; refresh-token *consumption* endpoint, MFA, and RBAC scaffolding (`admin`/`trader`/`viewer` roles) **do not exist** in the merged trunk. A fuller design (rotating/revocable refresh tokens, RBAC, audit logging) exists independently on the `phase-3-auth-vault` branch but was not merged — see `DECISIONS.md` ADR-023.
  - [x] Structured logging setup (`structlog`) wired into FastAPI.
  - [x] Pre-commit hooks (`.pre-commit-config.yaml`: black/isort/ruff for backend, eslint for frontend).
- **Dependencies:** Phase 0.
- **Acceptance Criteria:** Partially met — CI/docker-compose/pre-commit now exist; RBAC/MFA/refresh-rotation remain the open gap.
- **Estimated Effort:** ~1 week remaining (RBAC/MFA/refresh-rotation, by merging or reimplementing `phase-3-auth-vault`'s design against the trunk's current schema).

---

## Phase 2 — Exchange Integration Layer ✅ COMPLETE

- **Objectives:** Implement the exchange-agnostic adapter interface and the first concrete CoinDCX adapter.
- **Deliverables:**
  - [x] `ExchangeProvider` interface (this repo's name for `IExchangeAdapter`) + shared domain models (`Ticker`, `OrderBook`, `Candle`, `Market`, `Trade`, `ExchangeAccount`, `ExchangeBalance`, `ExchangeConnectionStatus`). **Deliberately no `OrderRequest`/`OrderResult`** — no execution capability exists in this codebase at all (`ExecutionInterface` is a sketched, unimplemented, unwired stub).
  - [x] `CoinDCXProvider`: auth (HMAC signing), balance/ticker/orderbook/OHLCV retrieval, WebSocket market-data subscriptions, reconnection/backoff, error mapping. **No order placement/cancellation/status** — out of scope for this phase by explicit instruction.
  - [x] Adapter factory/registry (`app/exchanges/registry.py`) resolving the active adapter from config.
  - [x] Encrypted storage and retrieval of exchange API credentials (envelope encryption, `app/services/credential_vault.py`).
- **Dependencies:** Phase 1 (partial — sufficient subset was built alongside this phase; see `DECISIONS.md` ADR-011).
- **Acceptance Criteria:** Integration tests use `respx`-mocked HTTP (no CoinDCX sandbox was available) covering markets/ticker/candles/orderbook/trades retrieval, authenticated account info/balances, and error mapping. No CoinDCX-specific code exists outside `exchanges/coindcx/`.
- **Estimated Effort:** 3 weeks — actual: this session.

---

## Phase 3 — Market Data & Storage ✅ COMPLETE

- **Objectives:** Reliable ingestion, normalization, and storage of live and historical market data.
- **Deliverables:**
  - [x] Market Data Service consuming the CoinDCX adapter's feed (REST + WebSocket) and persisting normalized trades/candles to TimescaleDB-hypertable-ready tables (real TimescaleDB not available in the session sandbox to verify against — conditional hypertable creation is in migration `0001`).
  - [x] Historical OHLCV backfill job (`app/services/historical_downloader.py`) — on-demand + scheduled + manual + incremental modes, resumable, deduped.
  - [x] Redis caching for hot ticker/orderbook snapshots (`app/services/cache.py`) — fails soft if Redis is unreachable.
  - [x] Retention policies for `market_trades`/`ticker_snapshots`/`order_book_snapshots`/`connection_events`. **No continuous aggregates yet** (multi-timeframe candle rollups) — not needed until a consumer requires them.
- **Dependencies:** Phase 2.
- **Acceptance Criteria:** Partially verified — the ingestion/backfill/sampling logic is unit- and integration-tested against `MockExchangeProvider` and sqlite; not yet run against a real exchange feed or Postgres+TimescaleDB for a sustained period (no live CoinDCX network access or Postgres instance in the session sandbox).
- **Estimated Effort:** 2 weeks — actual: this session (combined with Phase 2).

---

## Phase 4 — Strategy Engine & Technical Indicators ✅ COMPLETE (merged from `phase-6-strategy-signals` — see `DECISIONS.md` ADR-020/ADR-024)

- **Objectives:** Pluggable strategy framework and a shared indicator library.
- **Deliverables:**
  - [x] `IStrategy` interface, `StrategySignal` model — `backend/app/strategies/interface.py` (original boundary stub, unchanged) plus a second, real `IStrategy` ABC in `backend/app/strategies/base.py` used by the concrete strategies below.
  - [x] Indicator library (SMA/EMA, RSI, MACD, Bollinger Bands, ATR, ADX, ROC, Momentum, VWAP), look-ahead-safe with explicit warm-up handling — `backend/app/strategies/features/indicators.py`.
  - [x] 5 reference deterministic strategies (trend-following, momentum, mean-reversion, breakout, DCA) — `backend/app/strategies/{trend_following,momentum,mean_reversion,breakout,dca}.py`.
  - [ ] Strategy configuration storage (DB-backed, versioned parameters) — strategies are configured per-request via `StrategyConfig`/`build_config`, not persisted to the DB.
- **Dependencies:** Phase 3.
- **Acceptance Criteria:** Met for signal generation (regime detection, ensemble, filter chain, no-look-ahead backtesting, all with dedicated leakage tests) — not met for persisted strategy configuration.
- **Estimated Effort:** Complete except config storage (~2–3 days remaining).
- **Known caveat:** kept its own `Candle`/`Timeframe` types (`app/strategies/market_types.py`), independent of `app/domain/market.py` used by exchanges/execution/backtesting, and its own backtest runner (`app/strategies/backtest.py`) independent of `app/backtesting/`'s `BacktestRunner`. Not yet unified with either — see `DECISIONS.md` ADR-024 and `CLAUDE.md` §9 Known Issues before assuming interchangeability.

---

## Phase 5 — Risk Engine ⚠️ PARTIALLY COMPLETE

- **Objectives:** Implement the mandatory, non-bypassable risk gate described in `RISK_ENGINE.md`.
- **Deliverables:**
  - [ ] Position sizing (fixed-fractional, volatility-adjusted).
  - [x] Exposure caps (per-asset only, via a Demo Account's own configured `max_position_size_pct`/`max_capital_deployed_pct` — not per-strategy or true portfolio-level across multiple accounts) — `BasicDemoRiskGate` (`backend/app/risk/interface.py`).
  - [ ] Max daily loss / drawdown circuit breaker with auto-flatten.
  - [x] Stop-loss/take-profit and trailing-stop enforcement — simulation-side (`app/execution/stops.py`), not risk-engine-mandated (Live mode doesn't exist to mandate it for).
  - [ ] Manual + automatic kill switch.
  - [~] Per-mode (Demo/Forward-Test/Live) configurable limits — Demo only; Forward-Test/Live modes don't exist yet, so the "Live ≤ Forward-Test-validated" constraint has nothing to enforce against.
- **Dependencies:** Phase 4 (needs `StrategySignal`/decision shape), Phase 1 (config/DB).
- **Acceptance Criteria:** Unit tests demonstrate every risk rule vetoing or downsizing a trade in isolation (both `tests/unit/test_risk_gate.py` for `BasicDemoRiskGate` and the fuller `RiskEngine`'s own suite); an integration test proves the kill switch blocks all new orders platform-wide within one polling cycle (`tests/integration/test_risk_pipeline.py::test_kill_switch_blocks_new_entries_but_not_exits`, against the standalone `RiskEngine`).
- **Estimated Effort:** 2–3 weeks remaining (unifying the two gates below, DB-backed config, real Portfolio Service wiring).
- **Implementation note:** two gates exist today, not yet unified. `BasicDemoRiskGate` (`app/risk/interface.py`) is the one actually wired into `DemoExecutionEngine`'s order path (Phase 6) — it only enforces a Demo Account's own configured limits, no position sizing/drawdown breaker/kill switch. A separate, much fuller `RiskEngine` (capital reservation, position sizing — fixed-capital/%, risk-per-trade, ATR-based, volatility-/confidence-/liquidity-adjusted —, exposure/single-asset/correlated-group caps, daily/weekly loss limits, drawdown circuit breaker, all nine circuit breaker types, emergency stop, kill switch, versioned `RiskConfiguration`, full audit logging) was built standalone and is mounted read/write at `/api/v1/risk`, but is **not** wired in front of the Execution Engine yet — see `docs/risk-engine.md` and `TASKS.md`. This phase is not complete until the two are unified into one mandatory gate, backed by DB-persisted configuration and a real Portfolio Service for exposure/PnL (Phase 13).

---

## Phase 6 — Execution Engine & Demo Trading ✅ COMPLETE (this session — external task spec "Phase 5")

- **Objectives:** Order Management System and the first fully working end-to-end mode: Demo Trading.
- **Deliverables:**
  - [x] OMS with idempotent submission (client order IDs). Retry/backoff and reconciliation loop are N/A for Demo mode (no exchange calls exist to retry/reconcile against) — relevant once Live mode (Phase 12) exists.
  - [x] `SimulatedExecutionAdapter` — `DemoExecutionEngine` (`backend/app/execution/demo_engine.py`): order-book-walk or synthetic-candle-volume market/limit fills, configurable fees/slippage/spread-capture/latency, partial fills with reservation (no double-spend), stop-loss/take-profit/trailing-stop.
  - [x] Demo mode wiring: (manual order / future-Strategy-Engine signal) → `BasicDemoRiskGate` → `DemoExecutionEngine` → `VirtualLedger`/`Position` — end-to-end via `POST /api/v1/demo/accounts/{id}/orders` and the frontend (`frontend/src/app/demo/`). No automated Strategy Engine exists yet to originate signals unattended (Phase 4 partial).
- **Dependencies:** Phases 2, 4 (partial — boundary only), 5 (partial — `BasicDemoRiskGate` only).
- **Acceptance Criteria:** Met for manual/API-driven orders: a user can place a Demo order and observe simulated fills and portfolio updates end-to-end via API and UI, matching `BasicDemoRiskGate`-approved decisions exactly (verified in a real browser this session). Not yet met for "enable a strategy" since no strategy exists.
- **Estimated Effort:** 2–3 weeks — actual: this session (combined with Phase 7).

---

## Phase 7 — Backtesting Engine ✅ COMPLETE (this session — external task spec "Phase 5", combined with Market Replay)

- **Objectives:** Historical simulation through the identical pipeline used for Demo/Live.
- **Deliverables:**
  - [~] Vectorized and event-driven backtest modes — event-driven only (`MarketReplayEngine`, `backend/app/backtesting/replay.py`); vectorized mode deferred as a performance optimization, not needed at current data scale.
  - [x] No-look-ahead-bias enforcement via simulation-clock-windowed data access — `MarketReplayEngine.window()` is the only look-ahead-safe accessor; `tests/unit/test_replay_engine.py::TestNoLookAhead`.
  - [x] Backtest job runner + result persistence — `BacktestRunner` (`backend/app/backtesting/runner.py`), synchronous (`POST /api/v1/backtests` runs and returns immediately — no async job queue yet, consistent with the still-open Celery-vs-Arq decision in `DECISIONS.md`), persisted to `backtests`/`backtest_trades`/`backtest_equity_points`. "Reusing the Analytics report format" doesn't apply yet — no separate Analytics Service exists (Phase 13); `app/backtesting/metrics.py` is the one shared computation both Demo and Backtest use today.
  - Additionally implemented (beyond this phase's own original scope, because the external task spec required it alongside Backtesting): Market Replay engine (play/pause/1x–100x/max speed, persisted sessions surviving an application restart, `/api/v1/replay/*`).
- **Dependencies:** Phases 3, 4 (partial), 5 (partial), 6 (reuses `DemoExecutionEngine` directly — no separate `SimulatedExecutionAdapter` class, since Demo mode already *is* simulated).
- **Acceptance Criteria:** Partially met — determinism is verified (`tests/unit/test_replay_engine.py::TestDeterminism`: identical equity curve regardless of step-by-step vs. `run_to_completion`), but no reference *strategy* exists yet to regression-test trade counts/PnL against (Phase 4 partial); results format is the same `PerformanceMetrics` used for Demo Trading.
- **Estimated Effort:** 3 weeks — actual: this session (combined with Phase 6).

---

## Phase 8 — Forecasting Models ✅ COMPLETE (this session — external task spec "Phase 7"; see `docs/model-selection.md`, `DECISIONS.md` ADR-026+)

- **Objectives:** Serve pre-trained forecasting models as one signal source into the Decision Pipeline.
- **Deliverables:**
  - [x] `ForecastModel` interface (`app/forecasting/interface.py`) — `initialize`/`validate_input`/`prepare_input`/`forecast`/`estimate_uncertainty`/`health_check`/`metadata`/`shutdown`, matching the task spec's adapter contract more closely than the originally-sketched `predict(symbol, horizon)` shape (kept closer to the real research requirements: explicit validation, uncertainty, and health steps).
  - [x] Model registry/versioning: `app/forecasting/registry.py` — lazy-singleton `ForecastModelRegistry`, swappable by `model_id`, never loads a model at process startup.
  - [x] At least one pre-trained model integrated, **zero-shot, not trained** (task instructions explicitly forbid training from scratch): `amazon/chronos-bolt-small` via `chronos-forecasting` (optional dependency), plus 4 statistical baselines (naive/drift/moving-average/SES) as the mandatory comparison points.
  - [x] Standardized `Forecast` object (`app/forecasting/schema.py`), prediction/interval/uncertainty/direction/confidence kept explicitly distinct.
  - [x] Look-ahead-safe input pipeline, inference cache, health tracking, optional calibration, forecast evaluation metrics, trading-relevant incremental-value test (reuses the Strategy Engine's own backtest runner).
  - [x] `ForecastAwareStrategy`: the sole integration point with the Strategy Engine — can only downgrade a signal to HOLD, never originate or bypass one.
  - [x] Forecasting dashboard (`frontend/src/app/forecasting/page.tsx`).
- **Dependencies:** Phase 3 (historical data), Phase 4 (Strategy Engine, for `ForecastAwareStrategy`) — both satisfied by this point in the consolidated trunk.
- **Acceptance Criteria:** Met for zero-shot inference, standardized output, swappability (registry pattern — a `TimesFMForecastModel`/`Chronos2ForecastModel` adapter can be added without touching the Strategy Engine/Risk Engine/Execution Engine/dashboard/database), and incremental-value testing. **Not** met for "automated forecast-driven trade origination" — that's explicitly out of scope per the task's "the ML model must not bypass strategies" instruction, and belongs to the still-unstarted Decision Pipeline (Phase 10).
- **Actual Effort:** Completed in this session alongside the branch-consolidation work — see `DECISIONS.md` ADR-020 for why that consolidation was a prerequisite. A true end-to-end weight download/inference against the live model could not be verified in this sandbox (`huggingface.co` blocked by network policy) — see `docs/model-selection.md` §9.

---

## Phase 9 — AI Advisory Layer (Claude Integration)

- **Objectives:** Optional, non-authoritative Claude-based market analysis feeding the Decision Pipeline.
- **Deliverables:**
  - Structured prompt/response schema (`AdvisoryOpinion`: stance, confidence, rationale).
  - Async, cached, rate-limited Claude API integration that never blocks the core pipeline.
  - Per-strategy `advisory_enabled` / `advisory_weight` configuration.
  - Full logging of prompts/responses for audit, with secrets/PII exclusion.
- **Dependencies:** Phase 3 (market context to summarize), Phase 4 (slot in the pipeline).
- **Acceptance Criteria:** Disabling the Advisory Layer entirely leaves the pipeline fully functional; a simulated Claude API outage/timeout does not delay or block trade decisions beyond a configured advisory timeout.
- **Estimated Effort:** 2 weeks.
- **Implementation note:** the core logic (evidence packet, provider abstraction, versioned/injection-defended prompts, strict-schema decision validation, cache/rate-limit/budget guard, trigger system, decision policy, audit trail, post-trade analysis) was prototyped standalone and merged onto the trunk (`DECISIONS.md` ADR-031) — see `docs/llm-architecture.md` and `TASKS.md`. Market Data (Phase 3) and Risk Engine (Phase 5) now exist on the trunk too, but `DecisionEvidence` still isn't auto-assembled from their real output — a caller must hand-supply it. This phase is not complete until that wiring exists, along with a real Portfolio Service (Phase 13) and the real multi-source Signal Aggregator (Phase 10); the acceptance criteria above are unchanged.

---

## Phase 10 — Decision Pipeline (Signal Aggregation) — Done, plus an Autonomous Demo Trading Orchestrator built on top

- **Objectives:** Combine Strategy, Forecasting, Advisory, and Risk inputs into a single auditable `TradeDecision`.
- **Deliverables:**
  - Signal Aggregator with configurable, documented weighting/voting scheme. — **Done**: `app.decision_pipeline.pipeline.DecisionPipeline` reuses `app.ai_advisory.policy.DefaultDecisionPolicy` as the aggregator (a deliberate reuse decision, not a new numeric-weight formula — see `DECISIONS.md` ADR-032).
  - `TradeDecision` model + immutable Decision Audit Log persistence. — **Done**: `app.decision_pipeline.models.TradeDecision`; persisted as an append-only `ExecutionEvent` row per decision (reuses the existing table rather than adding a new one).
  - Full wiring: all upstream signal sources → Aggregator → Risk Gate → Execution. — **Done**: Strategy → Forecast → AI Advisory → Aggregator → real `RiskEngine.evaluate()` → `DemoAccountService.place_order()`.
- **Dependencies:** Phases 4, 5, 8, 9. All satisfied on the trunk before this phase started.
- **Acceptance Criteria:** Every decision (traded or not) is reconstructable from the audit log, including each contributing signal and the risk check outcome — **met**, see `docs/autonomous-demo.md` §3 and `TradeDecision.to_audit_payload()`. Changing aggregation weights is a config change, not a code change — **partially met**: which `DecisionPolicy` implementation runs is pluggable (it's a `Protocol`), but `DefaultDecisionPolicy`'s own agreement thresholds are not yet externalized to config.
- **Estimated Effort:** 2–3 weeks. Actual: one session, alongside the branch consolidation that was this same session's prerequisite work.
- **Additionally delivered, beyond this phase's own listed scope** (external task label "Phase 10: Autonomous Demo Trading Orchestrator"): `app.orchestrator.trading_orchestrator.TradingOrchestrator` — a continuous, DEMO-ONLY loop driving the Decision Pipeline from polled market data, a deterministic (never LLM-gated) position monitor, reconciliation, an explicit bot state machine, and a control API at `/api/v1/orchestrator/bots`. See `docs/autonomous-demo.md` for the full design and explicit "Known Limitations" (no frontend dashboard, no multi-bot supervisor beyond a per-process registry, the two risk gates still not unified, and more) — this Orchestrator layer is not itself part of Phase 10's own deliverables above; it's additive scope this session also completed.

---

## Phase 11 — Forward Testing ✅ SUBSTANTIALLY COMPLETE (this session)

- **Objectives:** Continuous, unattended paper-trading validation against live data before Live promotion.
- **Deliverables:**
  - [x] Forward-Test Runner (`ForwardTestRunner`, `backend/app/forward_testing/runner.py`), reusing the full existing pipeline (`DecisionPipeline` → `RiskEngine` → `DemoExecutionEngine`/`DemoAccountService`) fed real-time-polled market data via the existing `MarketPoller`/`ExchangeReadOnlyClient` — no parallel decision system, no `SimulatedExecutionAdapter` reimplementation (the existing `DemoExecutionEngine` already *is* that adapter).
  - [x] DB-persisted, restart-recoverable session state (`ForwardTestSession`, `app/forward_testing/recovery.py`) — the one genuine gap the Decision Pipeline's own `TradingOrchestrator` had (`docs/autonomous-demo.md` §16).
  - [x] Rolling metrics (24h/7d/30d/all, market/strategy/regime-scoped, sample-size-aware), reconciliation (decision→order→fill→position→wallet cross-check, auto-halt on CRITICAL), drift detection (win-rate/loss-streak/drawdown-based, auto-halt on severe degradation), forward-vs-backtest divergence flagging.
  - [x] A new, minimal Readiness Engine (`backend/app/readiness/`) consuming real forward-test evidence — 11 gates, every one `INSUFFICIENT_EVIDENCE` rather than a fabricated `PASS` when its evidence doesn't exist. **Not** part of the codebase before this session — see `DECISIONS.md` ADR-034.
  - [ ] Promotion policy engine (minimum duration + performance thresholds + risk-limit compliance auto-gating Live eligibility) — **not built**. Readiness *evidence* exists per-gate; an automated "this strategy is now Live-eligible" decision/workflow does not, and per `CLAUDE.md`'s explicit "do not claim profitability" instruction and this phase's own DEMO-ONLY mandate, was deliberately left as a human-reviewed judgment call rather than an automated gate — see `docs/forward-testing.md` §16.
  - [x] `/forward-testing` + `/forward-testing/[id]` dashboard — verified against a real running session in a real browser this session.
- **Dependencies:** Phases 6, 7, 10 — all present on this session's base branch (`origin/claude/phase-10-demo-trading-bsja1q`, not either of the two mislabeled "Phase 11"/"Phase 12" sibling branches — see `DECISIONS.md` ADR-034 for why those were deliberately not merged in).
- **Acceptance Criteria:** Met for evidence generation and dashboard visibility (every readiness gate's status and reasoning is visible via API and dashboard); **not** met for "a strategy cannot be flagged Live-eligible until..." specifically, since no automated promotion/flagging workflow exists — that remains explicit future work, gated behind Phase 12 (Live Trading) not existing yet regardless.
- **Estimated Effort:** 2 weeks — actual: this session. Full design: `docs/forward-testing.md`.

---

## Cross-Cutting: Quantitative Research & Evaluation Laboratory (external task label "Phase 12", built this session — see `docs/research-lab.md`, `DECISIONS.md` ADR-032, ADR-035)

This does not map onto any single phase above — it is a research/evaluation harness over Phases 4 (Strategy Engine), 5 (Risk Engine), 7 (Backtesting), 8 (Forecasting), 9 (AI Advisory), and 11 (Forward Testing/Readiness), answering "what actually improves the trading system" by reusing all of them rather than building a new trading-system component. Implements an ablation ladder (baseline → strategy → +forecast → +LLM → +forecast+LLM → +full-Risk-Engine), chronological walk-forward evaluation, Monte Carlo/bootstrap uncertainty estimation, parameter sensitivity, an overfitting/multiple-testing/regression warnings engine, a DB-backed experiment registry, a `StrategyCandidate` human-approval workflow, a CLI, an API, and a dashboard. It does **not** substitute for Phase 10 (Decision Pipeline) — its own `pipeline.py`/`execute.py` wiring is research-only (historical/simulated backtests), never a live/demo order-placement path — and it now reads real `ForwardTestSession`/`ReadinessEvidence` rows from Phase 11 as additional evidence rather than re-deriving a walk-forward-window proxy for that purpose. No experiment, candidate, or research report can change `Phase 12`'s own live-trading gate above, start/stop a `TradingOrchestrator` bot or `ForwardTestSession`, or auto-promote a candidate to `APPROVED_FOR_DEMO` — every promotion requires an explicit human-authenticated approval call, and nothing in `app/research/` imports `app/execution/live_engine.py` or any exchange order-placement client — see `tests/security/test_research_isolation.py`.

---

## Phase 12 — Live Trading Enablement

**Note (`DECISIONS.md` ADR-032):** a task arrived in this repo's session history under the external label "Phase 12" ("Production Infrastructure + Deployment + Reliability", explicitly DEMO ONLY) that does **not** correspond to this phase — it never touches Live/real-money execution and left every dependency below (Phases 10/11) untouched. That work is tracked against Phases 15/16/18 in `TASKS.md` instead. This phase — real-money Live trading — remains unstarted and still gated behind Phases 5/6/10/11 exactly as below.

- **Objectives:** Enable real-money execution via CoinDCX, gated by everything above.
- **Deliverables:**
  - `LiveExecutionAdapter` wired to the CoinDCX adapter's order endpoints.
  - Mandatory MFA + explicit opt-in step before an account can trade Live.
  - Additional Live-only safeguards: tighter default risk limits, manual kill switch prominent in UI, real-time alerting on every Live order.
- **Dependencies:** Phases 5, 6, 10, 11, and `SECURITY.md` controls in place.
- **Acceptance Criteria:** A strategy can only reach Live after passing Forward-Test promotion criteria; a full audit trail exists for every Live order; kill switch verified to halt Live trading within one polling cycle in a staged test.
- **Estimated Effort:** 2–3 weeks.

---

## Phase 13 — Portfolio Management & Analytics

- **Objectives:** Full position/PnL tracking and standard performance analytics across all modes.
- **Deliverables:**
  - Portfolio Service: positions, balances, realized/unrealized PnL, equity curve, exchange reconciliation job.
  - Analytics Service: Sharpe/Sortino, max drawdown, win rate, profit factor, exposure time, etc., shared across Backtest/Forward-Test/Live.
- **Dependencies:** Phases 6, 7, 11, 12.
- **Acceptance Criteria:** Portfolio state reconciles with exchange-reported balances within a defined tolerance; analytics for a Backtest and a Forward-Test run on the same strategy/window are computed via the identical code path.
- **Estimated Effort:** 2–3 weeks.

---

## Phase 14 — Frontend Dashboard

- **Objectives:** Full web UI covering all platform capabilities.
- **Deliverables:**
  - Live/Demo blotter, Portfolio & PnL views, Strategy lifecycle management (Draft → Backtest → Forward-Test → Live), Backtest runner UI, Risk configuration & circuit-breaker status, Decision Audit explorer, Alerts center.
  - Auth flows (login, MFA for Live), RBAC-aware views.
- **Dependencies:** Can start once core APIs from Phases 4–7 stabilize; full feature parity depends on Phases 10–13.
- **Acceptance Criteria:** A trader can, without touching the API directly, configure a strategy, backtest it, forward-test it, review the decision audit trail, and (once eligible) enable it Live — all from the UI.
- **Estimated Effort:** 5–6 weeks (can overlap with Phases 8–13).

---

## Phase 15 — Notifications & Alerting

- **Objectives:** Timely alerts for trade execution, risk breaches, and system errors.
- **Deliverables:** Notification Service (email + webhook at minimum, push optional later), event triggers wired from Execution/Risk/system health.
- **Dependencies:** Phase 10 (decision/order events to hook into).
- **Acceptance Criteria:** A risk-limit breach and a Live order fill each generate a delivered notification within a defined SLA in a staged test.
- **Estimated Effort:** 1–2 weeks.

---

## Phase 16 — Observability

- **Objectives:** Production-grade monitoring, metrics, and tracing.
- **Deliverables:** Prometheus metrics export, Grafana dashboards, structured log aggregation, error tracking (e.g., Sentry), health/readiness probes for all services.
- **Dependencies:** Phase 1 (logging foundation), meaningful once Phases 2–13 produce real traffic to observe.
- **Acceptance Criteria:** On-call can answer "is the platform healthy" and "why did trading pause" from dashboards alone, without reading raw logs.
- **Estimated Effort:** 2 weeks.

---

## Phase 17 — Security Hardening & Audit

- **Objectives:** Formal security review against `SECURITY.md` before any real funds are at risk.
- **Deliverables:** Dependency vulnerability scanning in CI, secrets-scanning in CI, penetration-test pass (internal or third-party) on auth and order-placement paths, review of encryption-at-rest for exchange credentials.
- **Dependencies:** Phase 12 substantially complete (Live trading code exists to audit).
- **Acceptance Criteria:** No critical/high findings open against the Live trading path; documented remediation for any medium findings.
- **Estimated Effort:** 2 weeks, ideally with an external reviewer.

---

## Phase 18 — Production Deployment

- **Objectives:** Reliable, scalable production hosting.
- **Deliverables:** Kubernetes manifests (or chosen managed platform equivalent), managed PostgreSQL/Timescale + Redis, CI/CD promotion pipeline (staging → production), rollback procedure, backup/restore verified.
- **Dependencies:** Phases 1–17 substantially complete.
- **Acceptance Criteria:** A production deploy can be performed and rolled back without downtime to market-data ingestion or open-position tracking; a restore-from-backup drill succeeds.
- **Estimated Effort:** 2–3 weeks.

---

## Phase 19 — Documentation Finalization & Handover

- **Objectives:** Ensure all documentation reflects the as-built system.
- **Deliverables:** Full pass over all 15 root docs to reconcile plan-vs-actual; `API_REFERENCE.md` complete and accurate; runbooks in `DEPLOYMENT.md` verified against real production steps.
- **Dependencies:** Phase 18.
- **Acceptance Criteria:** A new engineer can onboard using only the documentation set and reach a working local dev environment plus an understanding of production operations.
- **Estimated Effort:** 1 week.

---

## Cross-Cutting Notes

- **Testing and documentation are not a separate phase** — every phase above includes them as acceptance-criteria prerequisites, per the non-negotiable project rules in `CLAUDE.md`.
- **Live Trading (Phase 12) cannot start early.** It is intentionally gated behind Risk Engine (5), Execution+Demo (6), Backtesting (7), Decision Pipeline (10), and Forward Testing (11) — this ordering is a risk-management decision, not a scheduling default, and should not be compressed.
