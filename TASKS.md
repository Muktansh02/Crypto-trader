# TASKS.md — Task Tracker

Granular, checkbox-level task list. This file is expected to change often — update it every session. High-level phase context lives in `ROADMAP.md`; this file is the working list underneath it.

Conventions: `[ ]` not started, `[~]` in progress, `[x]` done. Group tasks under their `ROADMAP.md` phase.

---

## Phase 0 — Planning & Architecture

- [x] Write `CLAUDE.md`
- [x] Write `PROJECT_CONTEXT.md`
- [x] Write `ARCHITECTURE.md`
- [x] Write `TASKS.md` (this file)
- [x] Write `CHANGELOG.md`
- [x] Write `README.md`
- [x] Write `DECISIONS.md`
- [x] Write `ROADMAP.md`
- [x] Write `SECURITY.md`
- [x] Write `RISK_ENGINE.md`
- [x] Write `API_REFERENCE.md`
- [x] Write `DATABASE.md`
- [x] Write `DEPLOYMENT.md`
- [x] Write `TESTING.md`
- [x] Write `CONTRIBUTING.md`
- [x] Commit full documentation suite

## Phase 1 — Foundations (PARTIAL — CI/docker/pre-commit merged from `phase-1-project-scaffold`, see `DECISIONS.md` ADR-020/ADR-021; RBAC/refresh-rotation still open, see ADR-023)

- [x] Scaffold `backend/` and `frontend/` folder structure per `CLAUDE.md` §6 (subset actually needed so far)
- [x] Initialize backend Python project (`backend/pyproject.toml`, `requirements.txt`/`requirements-dev.txt`)
- [x] Initialize frontend TypeScript/Next.js project
- [x] Set up `docker-compose.yml` (API, frontend, PostgreSQL+TimescaleDB, Redis) — config-validated, not build-verified (no Docker daemon in sandbox)
- [x] Configure `pydantic-settings`-based config loading + `.env.example` (backend and frontend)
- [x] Set up structured logging (`structlog`)
- [x] Set up Alembic migrations tooling
- [x] Create base DB schema: `users`, `accounts` — **no `roles`/`user_roles` table yet**
- [~] Implement JWT auth: issuance done (`/auth/register`, `/auth/login`), Argon2id password hashing done; refresh-token *consumption* endpoint not implemented
- [ ] Implement RBAC scaffolding (`admin`/`trader`/`viewer`) — reference design exists on `phase-3-auth-vault` branch, not merged
- [x] Set up GitHub Actions CI (lint, type-check, unit tests, build) — `.github/workflows/ci.yml`
- [x] Add pre-commit hooks (`black`, `isort`, `ruff`, `eslint`, `prettier`)
- [x] Write foundational unit/integration tests for auth (`tests/integration/test_api_auth_and_exchange.py`)
- [x] Update `API_REFERENCE.md` with implemented auth endpoints
- [x] Update `DATABASE.md` with implemented schema
- [x] Update `CHANGELOG.md`

## Phase 2 — Exchange Integration Layer ✅ DONE (this session)

- [x] Define `ExchangeProvider` interface (`app/exchanges/base.py`) — this repo's name for `IExchangeAdapter`
- [x] Define shared domain models (`Ticker`, `OrderBook`, `Candle`, `Market`, `Trade`, `ExchangeAccount`, `ExchangeBalance`, `ExchangeConnectionStatus`) — **deliberately no `OrderRequest`/`OrderResult`**, no execution capability exists
- [x] Implement `CoinDCXProvider`: HMAC auth (`app/exchanges/coindcx/auth.py`)
- [x] Implement `CoinDCXProvider`: balance/ticker/orderbook/OHLCV REST calls
- [ ] ~~Implement `CoinDCXProvider`: order placement/cancellation/status~~ — **explicitly out of scope**, no such method exists on `ExchangeProvider`
- [x] Implement `CoinDCXProvider`: WebSocket market-data subscription + reconnection/backoff (`app/exchanges/coindcx/websocket.py`) — channel/event names are best-effort, see `DECISIONS.md` ADR-009
- [ ] ~~Implement `CoinDCXProvider`: WebSocket account-update subscription~~ — not documented/confirmed anywhere reachable; not implemented
- [x] Implement `ExchangeError` hierarchy + CoinDCX error-code mapping
- [x] Implement adapter factory/registry (`app/exchanges/registry.py`)
- [x] Implement encrypted storage/retrieval of exchange API credentials (`app/services/credential_vault.py`, envelope encryption)
- [x] Integration tests: `respx`-mocked HTTP (no CoinDCX sandbox was reachable in this environment) — `tests/integration/test_coindcx_provider.py`, `test_mock_provider.py`
- [x] Update `API_REFERENCE.md`, `DATABASE.md` (credential storage), `SECURITY.md`
- [x] Update `CHANGELOG.md`

## AI Advisory / LLM Market Intelligence Engine (standalone module, merged onto trunk — see `docs/llm-architecture.md`)

Built under a task-supplied "Phase 8" label that does not match this file's phase numbering (see note on Phase 9 below and `DECISIONS.md` ADR-031). Tracked here separately since it doesn't cleanly satisfy any single phase's acceptance criteria as written.

- [x] `DecisionEvidence` standardized evidence packet (reuses real Strategy Engine `Signal`/`MarketRegime`; documented placeholders for forecast/portfolio/risk) + per-item freshness/staleness tracking
- [x] `LLMProvider` abstraction: `OpenRouterProvider` (isolated, key-safe) + offline `MockLLMProvider` (default when no API key configured) + optional `FallbackProvider`
- [x] Configurable `FAST_MODEL`/`DEEP_MODEL` routing by `AnalysisMode` — no model name hardcoded outside config (`docs/llm-model-selection.md`)
- [x] Versioned prompts (`decision-analysis-v1`, `post-trade-analysis-v1`) — system/evidence/task/schema separation, explicit prompt-injection defense, hallucination defense (`UNKNOWN` over invention)
- [x] Strict JSON Schema + `LLMRawDecision`/`LLMDecisionContext` validation: schema/enum, NaN/Infinity rejection, numeric-sanity zone checks, `extra="forbid"`
- [x] `DecisionCache` (fingerprint/TTL), `RateLimiterGroup` (per-minute/hour/concurrency), `BudgetGuard` (daily/monthly/per-request), cost/token estimation
- [x] `TriggerEvaluator` (4 analysis modes, event-driven — no per-tick calls) + `EvidenceAgreementScore`/`DecisionQuality` + `DefaultDecisionPolicy` (Strategy+Forecast+LLM combination, ADR-004-safe)
- [x] `AuditTrail` (append-only) + `DecisionOutcome` research tracking + post-trade analysis (separate, non-mutating record)
- [x] Static import-boundary safety guard + credential-shaped-field guard + CRITICAL SECURITY TESTS + adversarial prompt-injection tests
- [x] Unauthenticated in-process API layer (`/api/v1/ai/analyze`, `/decisions`, `/decisions/{id}`, `/budget`)
- [x] 141 tests (unit/security/prompt-injection/integration) — merged onto the trunk's existing suite, see `TESTING.md` for the combined post-merge count
- [x] Mounted onto the trunk's running app at `/api/v1/ai` (`app/main.py`, this session's merge — see `DECISIONS.md` ADR-031)
- [ ] DB-backed decision/audit persistence (the trunk already has a DB — this engine just isn't using it yet)
- [ ] **Auto-assemble `DecisionEvidence` from the trunk's real Strategy Engine / Forecasting Service / Risk Engine / Portfolio output** instead of requiring a caller to hand-supply it — the trunk now has all of these, this module just isn't reading them yet; this is the most important open item, and largely Decision Pipeline (Phase 10) scope
- [ ] Auth on the API layer (the trunk already has JWT auth — `ai_router.py` isn't gated by it yet)
- [ ] Wiring into the real multi-source Signal Aggregator / Decision Pipeline (needs Phase 10)
- [ ] Historical-simulation/backtest sampling integration (the trunk's Backtesting Engine exists — this engine isn't hooked into it yet)
- [ ] AI Intelligence Dashboard / Decision Inspector frontend (needs Phase 14)
- [ ] Ablation / cost-vs-value experiment runner (research follow-up, not yet built)

## Risk, Position Sizing & Capital Management Engine (standalone module, merged onto trunk — see `docs/risk-engine.md`)

Built under a task-supplied "Phase 9" label that does not match this file's phase numbering (this repo's Phase 5 is "Risk Engine"; see note on Phase 5 below and `DECISIONS.md` ADR-030). Tracked here separately since it doesn't cleanly satisfy Phase 5's acceptance criteria as written (no DB, no auth, no real Portfolio Service, not yet wired in front of the Execution Engine).

- [x] Versioned, validated `RiskConfiguration` with hard platform ceilings (no profile, including AGGRESSIVE, can exceed them) + `conservative`/`balanced`/`aggressive`/`default_safe` profiles
- [x] `RiskDecisionContext` built on the *existing* Strategy Engine `Signal`/`PositionState` models (no duplication)
- [x] Modular position-sizing engine: fixed-capital, fixed-%, risk-per-trade, ATR-based, volatility-/confidence-/liquidity-adjusted — safest candidate always wins
- [x] Thread-safe, atomic capital reservation ledger (`CapitalLedger.try_reserve`) — proven race-free with real threads
- [x] Full ordered risk pipeline (`RiskEngine.evaluate`): data quality gate, spot-only short protection, exposure/single-asset/correlated-group caps, position-count limits, liquidity/spread/slippage/volatility checks, circuit breakers, loss-streak/strategy-health gate, regime- and evidence-based multipliers, stop-loss/take-profit/risk-reward validation, order-frequency/cooldown/duplicate-signal protection, atomic sizing + reservation
- [x] Daily/weekly loss limits with timezone-aware reset boundary; account-level drawdown circuit breaker with manual-reset recovery policy
- [x] All nine circuit breaker types (`DAILY_LOSS`, `MAX_DRAWDOWN`, `RAPID_LOSS`, `ABNORMAL_VOLATILITY`, `ABNORMAL_SPREAD`, `MARKET_DATA_FAILURE`, `EXECUTION_FAILURE`, `REPEATED_STRATEGY_LOSS`, `SYSTEM_HEALTH`); emergency stop; server-side kill switch (env-forceable, default off)
- [x] In-memory, append-only, bounded `RiskEventLog` (decisions, breaker trips, emergency-stop toggles, config version changes) — Rejected Trade Explorer / Risk Rule Inspector data source
- [x] Static import-boundary safety guard (reuses the Strategy Engine's scanner) + credential-field blocklist + structural "never increases risk" guarantee on `RiskDecision`
- [x] Unauthenticated in-process API layer (config/profile, evaluate, exposure, circuit breakers, emergency stop, kill switch, equity/exit bookkeeping hooks, audit-log endpoints)
- [x] Backtest integration: every BUY/SELL signal from the existing Strategy Engine backtest runner can be risk-gated end to end
- [x] 124 new tests (unit/integration/security), incl. real-thread concurrency tests and the CRITICAL tests named in the task spec (capital safety, drawdown, daily loss, stop-loss-required, live-safety); merged onto the trunk's existing suite — see `TESTING.md` for the combined post-merge count
- [x] Mounted onto the trunk's running app at `/api/v1/risk` (`app/main.py`, this session's merge — see `DECISIONS.md` ADR-030)
- [ ] DB-backed `RiskConfiguration`/audit-log persistence (needs DB-backed config work, not just Phase 1 existing — the trunk already has a DB, this engine just isn't using it yet)
- [ ] Auth on the API layer (the trunk already has JWT auth — `risk_router.py` isn't gated by it yet)
- [ ] Real Portfolio Service for exposure/PnL instead of the risk-owned `RiskEngineState` bookkeeping stand-in (needs Phase 13)
- [ ] **Unify with `BasicDemoRiskGate` and wire in front of `DemoExecutionEngine`** so approved decisions actually gate real demo orders (needs Decision Pipeline, Phase 10) — this is the most important open item
- [ ] Real order-book/liquidity/correlation data feed (the trunk's exchange/market-data layer exists — this engine isn't consuming it yet)
- [ ] Risk Dashboard / Risk Rule Inspector / Rejected Trade Explorer frontend (needs Phase 14)
- [ ] Continuously-monitored trailing-stop updater tied to live price ticks (needs Phase 11)

## Quantitative Research & Evaluation Laboratory (cross-cutting — external label "Phase 11" originally, "Phase 12" this session, see `docs/research-lab.md`, `DECISIONS.md` ADR-032, ADR-037, ADR-038)

Built across two prior sessions, reconciled onto one trunk and extended this session. Does not correspond to any single `ROADMAP.md` phase — it is a research/evaluation harness over Phases 4 (Strategy Engine)/5 (Risk Engine)/7 (Backtesting)/8 (Forecasting)/9 (AI Advisory)/11 (Forward Testing/Readiness), reusing all of them rather than duplicating any of them.

- [x] `ExperimentConfig` (YAML-driven, `experiments/*.yaml`), structural >100%-capital-deployment ceiling, reproducibility fingerprint
- [x] Chronological temporal splitting (train/validation/test) + expanding/rolling walk-forward window generation and evaluation
- [x] No-look-ahead enforced at three independent layers (structural `MarketDataWindow`, `MarketReplayEngine.window()` access pattern, explicit leakage regression test)
- [x] 5 baseline strategies (buy-and-hold, no-trade, naive-momentum, SMA-crossover, naive-forecast) as real `IStrategy`s
- [x] Ablation pipeline (A baseline → B strategy → C +forecast → D +LLM → E +forecast+LLM → F +full-Risk-Engine), reusing `BacktestRunner`/`DemoExecutionEngine`/`ForecastAwareStrategy`/`LLMIntelligenceEngine`/`RiskEngine` unmodified
- [x] Historical LLM replay with evidence caching and generous internal budget/rate limits for the offline `MockLLMProvider` path (no per-candle API spend)
- [x] Full Risk Engine integration for variant F (per-run `RiskEngine` instance, `update_equity`/`record_exit` wired per bar/closed trade)
- [x] Extended metrics: drawdown episodes, tail risk (VaR/ES approximation), trade distribution, profit-concentration fragility flag, exposure/turnover
- [x] Monte Carlo (seeded trade resampling, drawdown distribution, risk-of-ruin) + bootstrap (percentile confidence intervals)
- [x] Parameter sensitivity sweep with isolated-peak flag — now emits `FRAGILE_PARAMETER_REGION` (renamed this session, was `OVERFITTING`) — never auto-optimizes
- [x] Research warnings engine (leakage/insufficient-sample/overfitting/survivorship-bias/parameter-count/poor-OOS/backtest-forward-divergence/profit-concentration/multiple-testing, plus this session's `FRAGILE_PARAMETER_REGION`/`LOW_INCREMENTAL_VALUE`/`REGRESSION`) — collected, never hidden
- [x] Risk-adjusted ranking (never by return alone, transparent criteria)
- [x] Report generator (JSON/CSV/HTML) with a language-discipline regression guard
- [x] Backtest/forward-test divergence check — now prefers real, completed `ForwardTestSession` evidence when it exists for the strategy (this session, `drift.py::pull_real_forward_metrics`), falling back to the walk-forward-window proxy only when it doesn't
- [x] DB-backed experiment registry (`dataset_versions`/`experiments`/`experiment_runs`/`experiment_metrics`/`experiment_trades`/`experiment_equity_points`/`experiment_warnings`/`experiment_artifacts`, migration `0005`; `strategy_candidates` + indexed `experiments.strategy_id`, migration `0006`, this session; sqlite round-trip verified)
- [x] API (`/api/v1/research/*`, authenticated, mounted via the standard `api_router`) — plus this session's `/stats` and `/candidates*` endpoints
- [x] CLI (`python -m app.research.cli`: run-backtest/run-walk-forward/run-experiment/compare-experiments/generate-report/analyze-forward-test/run-sensitivity/run-monte-carlo) — `analyze-forward-test` now resolves real forward-test evidence automatically (this session)
- [x] 4 version-controlled experiment configs (`experiments/*.yaml`)
- [x] Dashboard (`/research`, `/research/[id]`) — plus this session's "Strategy Candidates" panel and "Mark as candidate" action
- [x] Import-boundary security guard + CRITICAL SAFETY TEST (`tests/security/test_research_isolation.py`) — extended this session with a candidate-workflow import scan, a static no-automatic-promotion AST proof, and unauthenticated-endpoint checks
- [x] CRITICAL leakage/backtest/fee/slippage/drawdown/reproducibility tests (`tests/integration/test_research_critical.py`, `tests/unit/research/test_metrics_ext.py`) — all pass
- [x] Full-ablation-ladder smoke test (`tests/integration/test_research_ablation_smoke.py`) — caught and fixed 4 real integration bugs (on_bar hook not wired to the runner; `as_of` read from an unset optional field; nonexistent `FeatureSet.atr_pct` reference; `ForecastAwareStrategy` wrapper never initialized) before commit; extended this session with an LLM-cost-tracking assertion
- [x] DB-backed API round-trip test (`tests/integration/test_research_api.py`)
- [x] `StrategyCandidate` human-approval workflow (this session) — `RESEARCH → CANDIDATE → REVIEW_REQUIRED → REJECTED | APPROVED_FOR_DEMO → DEPRECATED`; `APPROVED_FOR_DEMO` reachable through exactly one function requiring auth + non-empty justification; task-spec-named NO-AUTOMATIC-PROMOTION TEST passes
- [x] Readiness Integration (this session) — new `research_validation` gate, 12th gate `ReadinessEngine.evaluate()` runs
- [x] Cost Analysis / LLM ablation cost tracking (this session) — `VariantResult.llm_cost_usd`, `ComponentContribution.llm_cost_usd_delta`, `LOW_INCREMENTAL_VALUE` warning; task-spec-named ABLATION TEST passes
- [x] Overfitting Detection via train/validation/test generalization check (this session) — `app/research/overfitting.py`, opt-in; task-spec-named OVERFITTING TEST and CRITICAL TEST both pass
- [x] Multiple Testing Statistics endpoint (this session) — `GET /api/v1/research/stats`
- [x] 1008/1008 backend tests pass (37 new this session); `ruff`/`black`/`mypy` clean; frontend `next build`/`lint`/`tsc` pass
- [ ] No frontend unit tests for the research pages (covered by the backend API integration tests instead) — future session should add component tests matching `ForecastChart.test.tsx`
- [ ] No async job queue for experiment runs (synchronous, matching `POST /api/v1/backtests`'s existing convention) — same open Celery-vs-Arq question as elsewhere
- [ ] No object storage for reports (stored inline in Postgres) — revisit if report sizes become a real problem
- [ ] No parameter-heatmap visualization or Monte-Carlo-distribution chart in the dashboard — data is available via the API for a future richer pass
- [ ] No per-trade regime tracking — `minimum_sample.min_regimes_observed` conservatively reported as 1 rather than computed
- [ ] No automated Live-eligibility promotion-policy workflow on top of `APPROVED_FOR_DEMO` — still human-visible only, nothing consumes it automatically (deliberate, see `docs/research-lab.md` §26)
- [ ] Production-infra branch (`claude/phase-12-production-deployment-dk5szx`) still not merged onto this trunk — out of scope for this session's task
- [x] Update `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `DATABASE.md`, `API_REFERENCE.md`, `TESTING.md`, `SECURITY.md`, `CHANGELOG.md`, `ROADMAP.md`, `DECISIONS.md` (ADR-032, ADR-037, ADR-038); `docs/research-lab.md` (§19–§26, this session)

## Phase 3 — Market Data & Storage ✅ DONE (this session)

- [x] Market Data Service: live ingestion + normalization (`app/services/market_data_service.py`)
- [x] TimescaleDB hypertables for OHLCV/tick data (migration `0001`, conditional on extension presence — not verified against a real Postgres+TimescaleDB instance, none available in the session sandbox)
- [x] Historical OHLCV backfill job (`app/services/historical_downloader.py`) — backfill/incremental/scheduled/manual, resumable, deduped
- [x] Redis caching for hot ticker/orderbook snapshots (`app/services/cache.py`, fails soft)
- [x] Retention policies (90d trades, 30d ticker/orderbook snapshots, 180d connection events) — **no continuous aggregates yet** (not needed until a consumer requires multi-timeframe rollups)
- [x] Tests: ingestion correctness, backfill resumability/dedup (`tests/integration/test_market_data_service.py`, `test_historical_downloader.py`) — **query performance not benchmarked** (no real Postgres+TimescaleDB instance available)
- [x] Update `DATABASE.md`, `CHANGELOG.md`

### Additional (beyond this repo's own Phase 2/3 scope, done because the external task spec required them)

- [x] Reusable async HTTP client with retries/backoff/circuit breaker (`app/services/http_client.py`, `circuit_breaker.py`)
- [x] Central rate-limit manager (`app/services/rate_limiter.py`)
- [x] Order-book state manager: snapshot/delta/staleness/sequence-gap/duplicate detection (`app/services/orderbook_manager.py`)
- [x] Market-data freshness/health tracker (`app/services/market_health.py`)
- [x] `MockExchangeProvider` + `MockWebSocketFeed` (`app/exchanges/mock/`)
- [x] Minimal read-only FastAPI app (auth, exchange connection, account, market data, health endpoints)
- [x] Minimal Next.js frontend: connection page + dashboard widgets, verified end-to-end in a real browser
- [x] 115 backend tests + 9 frontend tests, `ruff`/`mypy`/`eslint`/`tsc` clean

## Phase 4 — Strategy Engine & Technical Indicators ✅ DONE (merged from `phase-6-strategy-signals`, see `DECISIONS.md` ADR-020/ADR-024)

- [x] Define `IStrategy` interface and `StrategySignal` model — `app/strategies/interface.py` (original boundary stub) plus a real `IStrategy` ABC in `app/strategies/base.py`
- [x] Indicator library: SMA/EMA, RSI, MACD, Bollinger Bands, ATR, ADX, ROC, Momentum, VWAP — `app/strategies/features/indicators.py`
- [x] Per-timeframe indicator caching — `app/strategies/features/pipeline.py`'s `FeatureSet`
- [x] Reference strategy #1 (trend-following) — `app/strategies/trend_following.py`
- [x] Reference strategy #2 (mean-reversion) — `app/strategies/mean_reversion.py`
- [x] 3 additional reference strategies (momentum, breakout, DCA) — beyond the ROADMAP minimum of 2
- [ ] Strategy configuration storage (DB-backed, versioned) — configured per-request via `StrategyConfig`, not persisted
- [x] Tests against known fixture windows — `tests/unit/test_strategies.py`, `tests/unit/test_lookahead.py`, `tests/unit/test_warmup.py`, `tests/unit/test_indicators.py`
- [x] Update `DATABASE.md`, `API_REFERENCE.md`, `CHANGELOG.md`, `docs/strategy-engine.md`

## Phase 5 — Risk Engine (two gates exist, not yet unified — see DECISIONS.md ADR-019/ADR-030)

Note: the "Risk, Position Sizing & Capital Management Engine" section above already implements position sizing, exposure caps, circuit breakers, kill switch, and per-decision risk limits as a standalone module (merged onto this trunk this session) with in-memory config. This phase isn't complete in the sense that matters for `ROADMAP.md` acceptance criteria — DB-backed config, auth, a real Portfolio Service, and unification with the gate `DemoExecutionEngine` actually consults (`BasicDemoRiskGate`) — but the core logic does not need to be rewritten, only integrated and unified.

- [x] Position sizing: fixed-fractional (fixed-capital/fixed-% methods) — done standalone, see above
- [x] Position sizing: volatility-adjusted (plus ATR-based, confidence-adjusted, liquidity-adjusted — exceeds the 2 required) — done standalone, see above
- [x] Exposure caps: per-asset, per-strategy, portfolio-level (plus correlated-group) — done standalone, see above; `BasicDemoRiskGate` separately covers account-level-only caps and is the one actually wired into `DemoExecutionEngine` today
- [x] Max daily loss / drawdown circuit breaker — done standalone, see above; **auto-flatten not implemented** (needs the standalone engine wired to the real Execution Engine to actually close positions — the breaker halts *new* entries today)
- [x] Stop-loss / take-profit enforcement (validation at decision time, standalone engine; simulation-side enforcement separately in `app/execution/stops.py`) — done, see above
- [x] Trailing-stop management (never moves backward — `app/execution/stops.py::TrailingStopState`/`advance_trailing_stop`); continuous monitoring tied to live price ticks via the standalone engine still needs Phase 11
- [x] Manual kill switch — done standalone, see above
- [x] Automatic kill switch triggers (drawdown/daily-loss circuit breakers feed into the same reject path) — done standalone; exchange-connectivity-loss/reconciliation-drift triggers need Phase 13
- [ ] Per-mode risk limit configuration (Demo/Forward-Test/Live) — profiles exist (CONSERVATIVE/BALANCED/AGGRESSIVE) but not yet mode-scoped; needs DB-backed config storage
- [x] Unit tests per risk rule — `tests/unit/test_risk_gate.py` (`BasicDemoRiskGate`) + the standalone engine's own 124 tests
- [x] Integration test: kill switch blocks all order placement — done standalone against the `RiskEngine` gate (`tests/integration/test_risk_pipeline.py`); needs re-verification against the real Execution Engine once the two gates are unified
- [ ] **Unify `RiskEngine` and `BasicDemoRiskGate` into one mandatory gate in front of `DemoExecutionEngine`** — the most important remaining item, Decision Pipeline (Phase 10) scope
- [x] Update `RISK_ENGINE.md`, `CHANGELOG.md` — status notes added; full "Implemented" marking still needs the DB-backed version + unification above

## Phase 6 — Execution Engine & Demo Trading ✅ DONE (this session — task-spec "Phase 5")

- [x] OMS: idempotent order submission (client order IDs) — `Order.client_order_id`
- [ ] OMS: retry/backoff on transient errors — N/A for Demo mode (no exchange calls); relevant only once Live mode exists
- [ ] OMS: reconciliation loop — N/A for Demo mode; relevant only once Live mode exists
- [x] `SimulatedExecutionAdapter` — `DemoExecutionEngine` (`app/execution/demo_engine.py`), composing `market_simulator.py`/`stops.py`/`fees.py`/`slippage.py`/`latency.py`/`state_machine.py`
- [x] Wire Demo mode end-to-end (Strategy → Risk → Execution(sim) → Portfolio) — manual/API-driven order placement → `BasicDemoRiskGate` → `DemoExecutionEngine` → `VirtualLedger`/`Position` (no automated Strategy Engine exists yet to originate signals — orders are placed manually via `/api/v1/demo/accounts/{id}/orders` or a replay `on_bar` hook)
- [x] Tests: simulated fills, partials, cancellations — `tests/unit/test_demo_engine.py`, `tests/integration/test_demo_trading_api.py`
- [x] Order state machine (CREATED→SUBMITTED→OPEN→PARTIALLY_FILLED→FILLED, +REJECTED/CANCELLED/EXPIRED/FAILED) with tests for every valid/invalid transition — `app/execution/state_machine.py`, `tests/unit/test_order_state_machine.py`
- [x] Configurable fee model (per exchange/market/order-type/maker-taker/account/strategy) — `app/execution/fees.py` (placeholder default rate, `DECISIONS.md` ADR-016)
- [x] Configurable slippage model (fixed/volatility-adjusted/size-adjusted/order-book-aware) — `app/execution/slippage.py`
- [x] Spread capture at execution time (bid/ask/mid/spread/spread_pct on every `Fill`) — never assumes bid==ask
- [x] Configurable simulated latency — `app/execution/latency.py`
- [x] Partial fills with remainder tracking + reservation — `DECISIONS.md` ADR-018
- [x] Live-market paper trading (CoinDCX ticker/order-book → `DemoExecutionEngine` → virtual fill → virtual portfolio) — `app/services/demo_account_service.py`
- [x] Demo account config (initial capital, base currency, max capital, max position size, max open positions, fees, slippage, latency) — `DemoAccount` model + `/api/v1/demo/accounts` POST
- [x] Demo wallet (available/locked/asset/cash/portfolio value, unrealized/realized P&L, fees paid, total return/%) — `DemoWalletState`, `VirtualLedger.snapshot`
- [x] Trade journal (auto-generated per closed/reduced position) — `TradeJournalEntry`, `demo_trades` table
- [x] Demo dashboard (Overview/Portfolio/Positions/Orders/Trade History/Settings) — `frontend/src/app/demo/`
- [x] Manual demo order placement UI + API, cancel, close position, reset account
- [x] Critical safety test: demo order cannot reach any CoinDCX live order endpoint — `tests/security/test_no_live_execution.py`
- [x] Update `API_REFERENCE.md`, `DATABASE.md`, `SECURITY.md`, `CHANGELOG.md` — done this session

## Phase 7 — Backtesting Engine ✅ DONE (this session — task-spec "Phase 5", combined with Market Replay)

- [ ] Vectorized backtest mode — not implemented; only event-driven exists (adequate at this data scale; vectorized mode would be a performance optimization, not a correctness requirement, for a later phase)
- [x] Event-driven backtest mode — `MarketReplayEngine.run_to_completion` (`app/backtesting/replay.py`) via `BacktestRunner` (`app/backtesting/runner.py`)
- [x] No-look-ahead-bias enforcement (simulation-clock windowing) — `MarketReplayEngine.window()` is the only look-ahead-safe candle-history accessor; `tests/unit/test_replay_engine.py::TestNoLookAhead`
- [x] Backtest job runner + result persistence — synchronous (`POST /api/v1/backtests` runs and returns the result immediately; no async job queue yet, consistent with no Celery/Arq decision made — `DECISIONS.md` open questions), persisted to `backtests`/`backtest_trades`/`backtest_equity_points`
- [ ] Reuse Analytics report format — no separate Analytics Service exists yet (repo Phase 13); `app/backtesting/metrics.py` is the shared computation both Demo and Backtest use today
- [x] Regression tests against known reference strategy/window — determinism tests instead (`tests/unit/test_replay_engine.py::TestDeterminism`); no reference *strategy* exists yet (repo Phase 4) to regression-test against
- [x] Market Replay engine: play/pause/speed control (paused/1x/2x/5x/10x/50x/100x/max), persisted sessions surviving restart — `MarketReplaySession`, `/api/v1/replay/*`
- [x] Performance metrics: total return, cumulative P&L, win/loss rate, avg win/loss, profit factor, max/avg drawdown, recovery factor, avg trade duration, expectancy, volatility, Sharpe/Sortino/Calmar — `app/backtesting/metrics.py`, unavailable metrics labeled `None` + `warnings`, never fabricated
- [x] Reproducibility metadata (dataset/strategy/config/fee/slippage/execution-model/software version + timestamp) — `ReproducibilityMetadata`, persisted per backtest
- [x] Update `TESTING.md`, `CHANGELOG.md` — done this session

## Phase 8 — Forecasting Models ✅ DONE (this session — external task spec "Phase 7"; see `docs/model-selection.md`)

- [x] Research pre-trained models (Chronos-Bolt, Chronos-2, TimesFM, Lag-Llama, TimeGPT) against the task's evaluation criteria — `docs/model-selection.md`
- [x] Define `ForecastModel` interface (initialize/validate_input/prepare_input/forecast/estimate_uncertainty/health_check/metadata/shutdown) — `app/forecasting/interface.py`
- [x] Decide + document model registry approach — `app/forecasting/registry.py` (lazy-singleton, swappable by model_id), `DECISIONS.md`
- [x] Integrate a zero-shot pre-trained model (no training from scratch, per task instructions): `amazon/chronos-bolt-small` — `app/forecasting/chronos_model.py`
- [x] Statistical baselines (naive/drift/moving-average/SES) as mandatory comparison points — `app/forecasting/baselines.py`
- [x] Standardized `Forecast` object with prediction/interval/uncertainty/direction/confidence kept explicitly distinct — `app/forecasting/schema.py`
- [x] Look-ahead-safe input pipeline + data-quality gate — `app/forecasting/input_pipeline.py`
- [x] Inference caching, model health tracking — `app/forecasting/cache.py`, `health.py`
- [x] Optional, disabled-by-default calibration (never fine-tuning) — `app/forecasting/calibration.py`
- [x] Forecast accuracy metrics (MAE/RMSE/MAPE/sMAPE/MASE/directional accuracy/precision/recall/PI coverage) — `app/forecasting/evaluation.py`
- [x] Trading-relevant / incremental-value test, reusing the Strategy Engine's own backtest runner — `app/forecasting/trading_evaluation.py`
- [x] `ForecastAwareStrategy`: forecast can only downgrade a signal to HOLD, never originate/bypass one
- [x] Forecast storage (forecasts/forecast_evaluations tables, migration 0003) — `app/forecasting/storage.py`
- [x] API: `/api/v1/forecasting/{models,forecast,forecasts/{market},health}`
- [x] Forecasting dashboard — `frontend/src/app/forecasting/page.tsx`
- [x] Critical safety tests (no forbidden imports, no order placement, no credential access, no live-trading bypass) — `tests/security/test_forecasting_isolation.py`
- [x] Leakage tests (future-candle injection, gaps, staleness, unsupported horizon all rejected) — `tests/unit/test_forecasting_lookahead.py`
- [x] Reproducibility tests — `test_forecasting_baselines.py`, `test_forecasting_chronos_model.py`
- [ ] Production inference wiring against a real Postgres-backed deployment — only verified against sqlite in this sandbox
- [ ] Latency/perf validation against real Chronos-Bolt weights — could not run in this sandbox (`huggingface.co` blocked by network policy, see `docs/model-selection.md` §9); the adapter's own transformation logic is tested via a mocked pipeline instead
- [x] Update `API_REFERENCE.md`, `DATABASE.md`, `SECURITY.md`, `TESTING.md`, `CHANGELOG.md`, `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ROADMAP.md`, `DECISIONS.md`

## Phase 9 — AI Advisory Layer (Claude Integration) (blocked on Phase 10; logic largely prototyped standalone, now merged onto trunk)

Note: the "AI Advisory / LLM Market Intelligence Engine" section above already implements the evidence packet, provider abstraction, prompt/schema/validation pipeline, cache/rate-limit/budget guard, trigger system, decision policy, and audit trail as a standalone module, merged onto this trunk this session (see `DECISIONS.md` ADR-031) but still with no DB-backed persistence and no auth on its API layer. This phase is still "not started" in the sense that matters for `ROADMAP.md` acceptance criteria — the trunk's real market/forecast/portfolio/risk data (which now exists) still isn't wired into `DecisionEvidence` construction automatically — but the core logic does not need to be rewritten, only integrated, once Phase 10 (Decision Pipeline) lands.

- [x] Define `AdvisoryOpinion`-equivalent schema — done standalone as `LLMDecisionContext`/`LLMRawDecision`, see above
- [x] Structured prompt design for market-context summarization — done standalone (`decision-analysis-v1`, versioned)
- [x] Async LLM API client with timeout + caching + rate limiting — done standalone (`OpenRouterProvider` + `DecisionCache` + `RateLimiterGroup`)
- [ ] Per-strategy `advisory_enabled` / `advisory_weight` config — only a platform-wide `LLM_ENABLED` exists today; per-strategy weighting needs the real Signal Aggregator (Phase 10)
- [x] Prompt/response audit logging (secrets/PII excluded) — done standalone (`AuditTrail`, in-memory; `debug_log_prompts` gates raw prompt logging)
- [x] Tests: pipeline functions correctly with Advisory disabled; simulated timeout doesn't block trading — done standalone (141 tests, see above)
- [x] Update `ARCHITECTURE.md` §9.4, `CHANGELOG.md` — status notes added; full "Implemented" marking still needs the DB-backed, pipeline-integrated version

## Phase 10 — Decision Pipeline ✅ DONE (this session), plus an Autonomous Demo Trading Orchestrator built on top

- Target `TradeDecision` shape was independently recorded as design-only in `ARCHITECTURE.md` §11.1 (`DECISIONS.md` ADR-039) before this merge discovered the real implementation already existed on `phase-10-demo-trading-bsja1q` — §11.1 is retained as the Live Safety Gate/Phase 12 extension this Phase 10 implementation does not yet cover (kill switch/capital limit/daily loss limit as a distinct final check vs. folded into `RiskEngine`, and real CoinDCX order placement).
- [x] Signal Aggregator implementation — reuses `app.ai_advisory.policy.DefaultDecisionPolicy` rather than a new weighting scheme (deliberate decision, see `DECISIONS.md` ADR-032)
- [x] `TradeDecision` model — `app/decision_pipeline/models.py`
- [x] Immutable Decision Audit Log persistence — one `ExecutionEvent` row per decision (reuses the existing table)
- [x] Full wiring: Strategy + Forecasting + Advisory + Risk → Decision — `app/decision_pipeline/pipeline.py::DecisionPipeline.evaluate()`
- [x] Tests: full audit reconstructability — `tests/integration/test_decision_pipeline.py` (4 tests: real BUY with bracket orders, HOLD, kill-switch rejection, missing-stop-loss rejection)
- [x] Update `DATABASE.md`, `API_REFERENCE.md`, `CHANGELOG.md`
- [ ] Externalize `DefaultDecisionPolicy`'s agreement thresholds to config (currently code-level constants — "changing weights is a config change" acceptance criterion only partially met, see `ROADMAP.md` Phase 10)

### Autonomous Demo Trading Orchestrator (additive, beyond Phase 10's own listed scope — external task label "Phase 10")

- [x] `BotConfig`/`MarketConfig` — server-side-validated (pydantic) bot configuration, `app/orchestrator/config.py`
- [x] `BotState` explicit state machine + `BotHealth` — `app/orchestrator/state.py`
- [x] `assert_demo_only()` — third independent DEMO-ONLY layer, `app/orchestrator/safety.py`
- [x] `MarketPoller` — REST candle polling, candle-close dedup, never treats an in-progress candle as finalized — `app/orchestrator/market_poller.py`
- [x] `TradingOrchestrator` — start/pause/resume/stop/emergency_stop lifecycle, candle-close-triggered decision evaluation, deterministic position monitor, reconciliation loop — `app/orchestrator/trading_orchestrator.py`
- [x] Control API — `/api/v1/orchestrator/bots*` — `app/api/v1/orchestrator_routes.py`
- [x] 27 new tests (unit: candle dedup/state machine/config; integration: lifecycle + one real decision cycle; security: layered DEMO-ONLY proofs + AST import checks + live-HTTP-transport-monkeypatch behavioral test)
- [x] Update `docs/autonomous-demo.md` (new), `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `DATABASE.md`, `API_REFERENCE.md`, `TESTING.md`, `SECURITY.md`, `CHANGELOG.md`, `ROADMAP.md`, `DECISIONS.md`
- [ ] Frontend dashboard (no frontend work done this session — API-only)
- [ ] WebSocket/SSE push to a frontend (none exists anywhere in this trunk yet)
- [ ] Unify `BasicDemoRiskGate` and `RiskEngine` into one gate (`DECISIONS.md` ADR-033)
- [ ] WebSocket candle stream (currently REST polling only — CoinDCX WS manager covers ticker/order-book, not candles)
- [ ] Multi-bot supervisor UI/API beyond the per-process registry (resource budgeting, priority scheduling, cross-bot dashboard)
- [ ] Experiment-immutability tracking (`BotConfig.experiment_id` field exists; nothing snapshots/locks config once an experiment begins)
- [ ] External alerting integrations (email/Telegram/Discord/web push) — internal structured-log + decisions-endpoint only today
- [ ] Crash-recovery: a process restart loses `BotHealth`/task state (DB-backed demo account state is unaffected); no "recover and resume the exact bot that was running" flow
- [ ] AI Advisory wiring into a bot by default — currently `ai_engine=None` unless explicitly injected

See `docs/autonomous-demo.md` §16 for the complete "Known Limitations" list with full rationale for each item above.

## Phase 11 — Forward Testing ✅ SUBSTANTIALLY COMPLETE (this session)

- [x] Forward-Test Runner (`ForwardTestRunner`) reusing the existing Decision Pipeline/Risk Engine/Demo Execution stack, fed real-(polled)-time market data
- [x] DB-persisted, restart-recoverable session state (`ForwardTestSession` + `app/forward_testing/recovery.py`)
- [x] Real-time decision journal with full evidence + non-trade outcomes (`STALE_MARKET_DATA`/`INSUFFICIENT_CONFIDENCE`/etc.)
- [x] Critical accounting test (starting capital + realized/unrealized P&L − fees == equity, via the real `VirtualLedger`)
- [x] Rolling metrics (24h/7d/30d/all), market/strategy breakdowns, sample-size awareness
- [x] Reconciliation (decision→order→fill→position→wallet cross-check) with CRITICAL auto-halt
- [x] Drift detection (win-rate/loss-streak/drawdown) with DEGRADED/HALTED auto-halt
- [x] Forward-vs-backtest comparison + `BACKTEST_FORWARD_DIVERGENCE` flagging (configurable threshold)
- [x] New minimal Readiness Engine (`backend/app/readiness/`) — 11 gates, `INSUFFICIENT_EVIDENCE` never defaulted to `PASS` — did not exist in this repo before this session, see `DECISIONS.md` ADR-034
- [x] API (`/api/v1/forward-testing/*`) + dashboard (`/forward-testing`, `/forward-testing/[id]`) — dashboard verified against a real running session in a real browser
- [x] Security: DEMO-ONLY structural + behavioral proofs (`tests/security/test_forward_testing_demo_only.py`), live-config rejection (structural — `mode: Literal["demo"]`)
- [x] 35 new tests; 917/917 backend tests pass
- [ ] Promotion policy engine (duration + performance + risk compliance auto-gating Live eligibility) — **not built**, deliberate — see `docs/forward-testing.md` §16 and `ROADMAP.md` Phase 11's updated acceptance-criteria note
- [ ] External alert delivery (email/webhook) — log + persisted row only
- [ ] Per-session persisted LLM cost (the `cost` readiness gate is always `INSUFFICIENT_EVIDENCE` today)
- [ ] PDF report export — no PDF library exists in this repo's dependencies (JSON/CSV/HTML implemented)
- [x] Update `docs/forward-testing.md` (new), `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `DATABASE.md`, `API_REFERENCE.md`, `TESTING.md`, `SECURITY.md`, `CHANGELOG.md`, `ROADMAP.md`, `DECISIONS.md`, `DEPLOYMENT.md`

## Phase 12 — Live Trading Enablement (not started)

- Target order flow (Trade Proposal → Live Safety Gate → CoinDCX Adapter → Real Order → Reconciliation → halt-on-mismatch) recorded in `ARCHITECTURE.md` §11.1 (see `DECISIONS.md` ADR-040) — design only; whether the Live Safety Gate is a separate check or folds into the existing Risk Engine gate is still open.
- **Note:** two tasks arrived in this repo's session history labeled "Phase 12" that do **not** correspond to this section: "Research Lab, Ablation & Strategy Validation" (see Phase 10/11 sections above, `DECISIONS.md` ADR-037/038) and "Production Infrastructure + Deployment + Reliability, DEMO ONLY" (see `DECISIONS.md` ADR-039). The latter is tracked under Phases 15/16/18 below (each item it touched is marked `[~]` with a pointer to `app/ops/`/`docs/production-demo-deployment.md`/`docs/operations-runbook.md`/`docs/disaster-recovery.md`). This section (real-money Live trading) remains fully untouched and unstarted.
- [ ] `LiveExecutionAdapter`
- [ ] Mandatory MFA + explicit Live opt-in flow
- [ ] Live-only risk defaults + prominent kill switch in UI
- [ ] Real-time alerting on every Live order
- [ ] Staged test: kill switch halts Live trading within one polling cycle
- [ ] Update `SECURITY.md`, `RISK_ENGINE.md`, `CHANGELOG.md`

## Phase 13 — Portfolio Management & Analytics (not started)

- [ ] Portfolio Service: positions, balances, PnL, equity curve
- [ ] Exchange reconciliation job
- [ ] Analytics Service: Sharpe/Sortino/drawdown/win-rate/profit-factor/exposure-time
- [ ] Shared analytics code path across Backtest/Forward-Test/Live
- [ ] Update `DATABASE.md`, `API_REFERENCE.md`, `CHANGELOG.md`

## Phase 14 — Frontend Dashboard (not started)

- [ ] Auth flows (login, MFA)
- [ ] Live/Demo blotter
- [ ] Portfolio & PnL views
- [ ] Strategy lifecycle management UI
- [ ] Backtest runner UI
- [ ] Risk configuration & circuit-breaker status UI
- [ ] Decision Audit explorer
- [ ] Alerts center
- [ ] Update `README.md`, `CHANGELOG.md`

## Phase 15 — Notifications & Alerting (partially started via external "Phase 12" — see note above)

- [~] Notification Service (email + webhook) — `app/ops/alerts.py::AlertService` implements the dashboard-log + optional Telegram/Discord webhook path (email not implemented); not yet wired to Execution/Risk-circuit-breaker events specifically (only watchdog escalation fires an alert today) — see `docs/operations-runbook.md` "Alerts"
- [~] Event triggers from Execution/Risk/system health — watchdog escalation → `SystemStateService` HALTED + alert is implemented; Risk Engine circuit-breaker trips and repeated provider errors are not yet wired to `AlertService` (documented gap, not fixed)
- [ ] SLA validation tests
- [x] Update `ARCHITECTURE.md`, `CHANGELOG.md` — done as part of external "Phase 12"

## Phase 16 — Observability (partially started via external "Phase 12" — see note above)

- [ ] Prometheus metrics export
- [ ] Grafana dashboards
- [ ] Structured log aggregation
- [ ] Error tracking integration
- [x] Health/readiness probes — `/health`, `/health/live`, `/health/ready` (dependency checks + `ready_for_trading`), `/health/detailed` (heartbeat/watchdog/market-data/alerts), `/health/version` — see `API_REFERENCE.md` §13
- [x] Update `DEPLOYMENT.md`, `CHANGELOG.md` — done as part of external "Phase 12"

## Phase 17 — Security Hardening & Audit (partially started via external "Phase 12" — see note above)

- [~] Dependency vulnerability scanning in CI — `pip-audit`/`npm audit` added, advisory-only (non-blocking) for now given real outstanding advisories neither was mass-upgraded to fix; see `CLAUDE.md` §9
- [~] Secrets-scanning in CI — `gitleaks` added
- [ ] Penetration test on auth + order-placement paths
- [ ] Review encryption-at-rest for exchange credentials
- [x] Update `SECURITY.md`, `CHANGELOG.md` — done as part of external "Phase 12" (§2/§3/§5/§11d)

## Phase 18 — Production Deployment (partially started via external "Phase 12" — see note above; DEMO-only, not real-money production)

- [ ] Kubernetes manifests / managed platform config — deliberately not pursued; `docker-compose.prod.yml` + free-tier hosting analysis instead, see `docs/production-demo-deployment.md` §2
- [ ] Managed PostgreSQL/Timescale + Redis provisioning — no actual cloud deployment performed (no provider credentials in this sandbox); architecture/config is ready
- [ ] CI/CD promotion pipeline (staging → production)
- [x] Rollback procedure documented — `docs/disaster-recovery.md` "What happens if deployment rolls back?"; not tested against a real deployment (none exists)
- [x] Backup/restore drill — **actually run** this session against a real local PostgreSQL 16 instance (`scripts/{backup_db,restore_db}.sh`), not just documented — see `docs/production-demo-deployment.md` §7
- [x] Update `DEPLOYMENT.md`, `CHANGELOG.md` — done as part of external "Phase 12"; new `docs/production-demo-deployment.md`, `docs/disaster-recovery.md`, `docs/operations-runbook.md`

## Phase 19 — Documentation Finalization & Handover (not started)

- [ ] Full reconciliation pass over all 15 root docs
- [ ] Complete `API_REFERENCE.md`
- [ ] Verify `DEPLOYMENT.md` runbooks against real production steps
- [ ] Final `CHANGELOG.md` entry for v1.0

---

## Backlog / Unscheduled Ideas

- [ ] Multi-exchange: second adapter (e.g., Binance) to prove out the abstraction end-to-end
- [ ] Mobile-responsive dashboard pass
- [ ] Exportable PDF/CSV analytics reports
- [ ] Webhook-based third-party strategy signal ingestion
- [ ] Multi-tenant account support beyond single-operator use

## Carried-over from Phase 2/3 session (not blocking, but should not be forgotten)

- [ ] Verify CoinDCX WebSocket channel/event names (`app/exchanges/coindcx/constants.py`) against live `docs.coindcx.com` the moment it's reachable — current values are best-effort (`DECISIONS.md` ADR-009); switch `OrderBookStateManager` from always-snapshot to real incremental deltas once the protocol is confirmed (ADR-013).
- [ ] Run Alembic migration `0001` against a real PostgreSQL + TimescaleDB instance and verify hypertable/retention-policy creation (only sqlite was available in the session sandbox).
- [ ] Upgrade frontend to Next.js 16.x + React 19 to close the remaining `npm audit` advisories (`DECISIONS.md` ADR-014) — verify App Router pages still work after the bump.
- [ ] Complete remaining Phase 1 (Foundations) scope: docker-compose dev environment, CI pipeline, RBAC (`admin`/`trader`/`viewer`), MFA, refresh-token rotation/revocation, pre-commit hooks.
- [ ] Wire a `/api/v1/ws` multiplexed WebSocket gateway so the frontend can subscribe to live ticks/order-book updates directly, instead of only REST-polling `/market/*` (the backend's internal CoinDCX WebSocket manager and `MarketDataService` already exist — only the frontend-facing broadcast layer is missing).

## Carried-over from this session (Demo Trading / Backtesting / Replay)

- [ ] `tests/integration/test_market_data_service.py::test_ticker_sampling_throttles_db_writes` and `::test_handle_orderbook_event_updates_state_manager_and_samples` were observed intermittently failing in this session's sandbox (reproduced on the unmodified Phase 4 baseline too via `git stash`, so unrelated to this session's changes) while background dev-server processes were competing for resources; the full suite ran green (339/339) consistently once those were stopped. Likely resource-contention flakiness, not a logic bug — worth a closer look if it recurs in CI.
- [ ] Run Alembic migration `0002` against a real PostgreSQL + TimescaleDB instance (only sqlite was available in the session sandbox — upgrade/downgrade/upgrade round-trip verified there).
- [ ] Verify CoinDCX's actual published fee schedule and replace `app/execution/fees.py::DEFAULT_PLACEHOLDER_FEE_RATE` — currently a documented 10bps/10bps placeholder, not CoinDCX's real rate (`DECISIONS.md` ADR-016).
- [ ] Implement the full `RISK_ENGINE.md` Risk Engine (repo Phase 5) — position sizing, portfolio-wide exposure caps, drawdown circuit breaker, kill switch — and wire it in as (or alongside) the `RiskGate` `BasicDemoRiskGate` currently satisfies.
- [ ] Implement the Strategy Engine (repo Phase 4) and wire a real `on_bar` hook into `MarketReplayEngine`/`BacktestRunner` so backtests exercise actual trading logic, not just the execution/portfolio/metrics machinery.
- [ ] Vectorized backtest mode (performance optimization once real strategies make backtests slow enough to matter).
- [ ] A `/api/v1/ws`-based live-paced Market Replay stream (`MarketReplayEngine.run_paced` already exists server-side; only a WebSocket gateway to drive it from the frontend without polling `advance()` is missing) — same underlying gap as the WebSocket-gateway item above.
