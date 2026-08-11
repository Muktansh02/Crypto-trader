# CLAUDE.md — Instructions for Future Claude Sessions

**Read this file completely before writing any code or documentation in this repository.**

This file is the operating manual for any Claude session (or human contributor) working on the AI Algorithmic Crypto Trading Platform. It tells you what the project is, what state it is in, how to work, and what not to do.

---

## 1. Project Overview

An enterprise-grade AI-assisted algorithmic crypto trading platform supporting Demo Trading, Live Trading, AI-Assisted Decision Support, Historical Backtesting, Forward Testing, Strategy Management, Portfolio Management, Risk Management, and Analytics. Initial exchange support: **CoinDCX only**, but the architecture must allow additional exchanges to be added without changing core code.

This is **not** a simple trading bot. It is a decision-support and execution platform where trade decisions are formed by combining:
1. Technical indicators
2. Pre-trained forecasting models
3. Deterministic strategies
4. A mandatory Risk Engine gate
5. Optional Claude (LLM) advisory analysis

No single source (especially not a single LLM call) is ever allowed to trigger a trade on its own. See `ARCHITECTURE.md` §9 for the full Decision Pipeline design.

## 2. Architecture Summary

Read `ARCHITECTURE.md` in full — it is the authoritative design document. In short: a Python/FastAPI backend organized in layers (`api → services → domain ← repositories`, plus `adapters` for external systems), a React/Next.js frontend, PostgreSQL+TimescaleDB for storage, Redis for cache/queue, and an exchange-agnostic adapter layer with CoinDCX as the first implementation. All trading decisions flow through a single Decision Pipeline gated by a non-bypassable Risk Engine.

## 3. Current Progress

**As of this session, the repository trunk spans all nine previously-independent phase branches (consolidated in an earlier part of this session — see `DECISIONS.md` ADR-020/ADR-030/ADR-031) plus a new Phase 10 Decision Pipeline / Autonomous Demo Trading Orchestrator built on top of that consolidated trunk.** Every session from Phase 1 onward had been developed on its own branch, forked from the Phase 0 docs-only commit, and never merged into another. **Do not assume this file's history is a simple linear progression** — it describes the current state of the consolidated trunk, not any one branch's own narrative.

Application code exists under `backend/` (Python/FastAPI) and `frontend/` (Next.js/TypeScript). Read `PROJECT_CONTEXT.md` for the full current-state snapshot before continuing work.

### Completed Phases
- [x] Phase 0: Project planning, architecture design, and full documentation suite.
- [~] Phase 1 (Foundations) — **partial**: repo scaffolding, CI/CD (GitHub Actions), Docker + docker-compose (dev/prod overlays), pre-commit hooks, config/secrets loading, structured logging, base DB schema for `users`/`accounts`/`exchange_credentials`, minimal JWT auth (register/login, Argon2id hashing, no MFA/RBAC/refresh-rotation). A fuller auth/RBAC/refresh-rotation design and a fuller DB schema (portfolio/risk/notifications/analytics/audit/journal/watchlist/ai/system tables) were built independently on the `phase-3-auth-vault`/`core-domain-database` branches but were surveyed, not merged — see `DECISIONS.md` ADR-023. Docker images are config-validated but not build-verified (no Docker daemon in this session's sandbox).
- [x] Phase 2 (Exchange Integration Layer): `ExchangeProvider` interface, `CoinDCXProvider` (REST, HMAC auth, error mapping), `MockExchangeProvider`, adapter registry, encrypted credential vault (envelope encryption).
- [x] Phase 3 (Market Data & Storage): `MarketDataService`, historical candle downloader (resumable, deduped, batched), `OrderBookStateManager`, `MarketHealthTracker`, TimescaleDB-hypertable-ready schema + retention policies, Redis hot-cache for ticker/order-book.
- [x] Phase 4 (Strategy Engine & Technical Indicators): causal indicator library (SMA/EMA/RSI/MACD/ATR/Bollinger/ADX/ROC/Momentum/VWAP), look-ahead-safe feature pipeline + data quality gate, deterministic regime detection, 5 reference strategies (trend-following, momentum, mean-reversion, breakout, DCA), non-averaging signal ensemble, signal filter chain, no-look-ahead backtest runner. Mounted at `/api/v1/strategies`, `/api/v1/signals/generate`, `/api/v1/regimes/detect`, `/api/v1/backtests/run` (`backend/app/strategies/`, `backend/app/api/v1/strategy_routes.py`). Kept its own `Candle`/`Timeframe` types at `app/strategies/market_types.py`, independent of `app/domain/market.py` (used by exchanges/execution/backtesting) — see `DECISIONS.md` ADR-024 before assuming these are interchangeable. The original `backend/app/strategies/interface.py` boundary stub from an earlier session is unchanged and still present alongside the real engine.
- [~] Phase 5 (Risk Engine) — **standalone module, integrated into `main.py` but not yet DB/exchange-backed**: versioned/hard-ceiling-bounded risk configuration, modular position sizing, atomic capital reservation, exposure/drawdown/daily-loss circuit breakers, emergency stop, kill switch, full audit logging (`backend/app/risk/`, `backend/app/api/v1/risk_router.py`, mounted at `/api/v1/risk`). Built independently (external task label "Phase 9") against the Phase 6 Strategy Engine's own `Signal`/`MarketRegime` domain types, then merged onto this trunk this session — see `DECISIONS.md` ADR-030. Still backed by a single process-lifetime `RiskEngine` singleton rather than `app.state`/DB-backed config or persistence, and still not wired to `DemoAccountService`'s order-placement path as a mandatory gate — see `docs/risk-engine.md` §0/§15 and `RISK_ENGINE.md`. The earlier `RiskDecision`/`RiskGate`/`BasicDemoRiskGate` account-level gate (`backend/app/risk/interface.py`) still exists alongside it, unchanged, as a separate integration-boundary stub — the two are not yet unified into one gate.
- [x] Phase 6 (Execution Engine & Demo Trading): `DemoExecutionEngine` (order-book-walk or synthetic-candle-volume fills, configurable fees/slippage/spread-capture/latency, order state machine, stop-loss/take-profit/trailing-stop, order-quantity reservation preventing double-spend), `VirtualLedger`/position engine, Demo Account API + frontend dashboard. `LiveExecutionEngine` is a permanently disabled stub. **Critical safety test passes**: a demo order cannot reach any CoinDCX live order endpoint (`tests/security/test_no_live_execution.py`).
- [x] Phase 7 (Backtesting Engine): `MarketReplayEngine` (deterministic, no-look-ahead-by-construction, play/pause/speed control) + `BacktestRunner`, reusing `DemoExecutionEngine` directly; `metrics.py` (full performance suite, labels unavailable metrics rather than fabricating them); Market Replay implemented alongside. No vectorized mode. (This is a *second*, independent backtest runner from Phase 4's own `run_backtest` — the two are not yet unified; see `docs/strategy-engine.md` and this file's own Known Issues.)
- [x] Phase 8 (Forecasting Models — this session, external task spec "Phase 7"): pre-trained, zero-shot forecasting layer (`backend/app/forecasting/`) as an information source alongside the Strategy Engine — never a trade trigger. Selected model `amazon/chronos-bolt-small` (Apache-2.0, optional dependency — see `docs/model-selection.md`) plus 4 statistical baselines (naive/drift/moving-average/SES). `ForecastModel` adapter interface, standardized `Forecast` object (prediction/interval/uncertainty/direction kept explicitly distinct), look-ahead-safe input pipeline, inference cache, model health tracking, optional disabled-by-default calibration, forecast evaluation metrics, and `ForecastAwareStrategy` (can only downgrade a strategy signal to HOLD, never originate/bypass one — reuses the Strategy Engine's own backtest runner for incremental-value testing). API at `/api/v1/forecasting/*`, dashboard at `/forecasting`. **Critical safety test passes**: `tests/security/test_forecasting_isolation.py`. A real end-to-end Chronos-Bolt weight download could not be verified in this session's sandbox (`huggingface.co` blocked by network policy) — see `docs/model-selection.md` §9.
- [~] Phase 9 (AI Advisory Layer) — **standalone module, merged onto trunk this session, no auth/persistence/real-evidence wiring**: structured `DecisionEvidence` packet, versioned prompts, `OpenRouterProvider` + offline `MockLLMProvider` default, strict-schema response validation with numeric sanity checks, decision caching/rate-limiting/budget guards, event-driven trigger system (never calls the LLM on every tick), evidence-agreement/decision-quality scoring, a Strategy+Forecast+LLM combination policy, append-only decision audit trail, post-trade analysis (`backend/app/ai_advisory/`, `backend/app/api/v1/ai_router.py`, mounted at `/api/v1/ai`). Built independently (external task label "Phase 8") before this trunk's Strategy/Forecasting/Risk infrastructure existed for it to advise over — see `DECISIONS.md` ADR-031. `DecisionEvidence` must currently be supplied whole in the request body; it is not yet auto-assembled from the trunk's real Strategy Engine/Forecasting/Risk Engine output. Never originates or bypasses a trade decision on its own — see `ARCHITECTURE.md` §9.3/§9.4.
- [~] Phase 10 (Decision Pipeline / Autonomous Demo Trading Orchestrator — this session, external task label "Phase 10"): `backend/app/decision_pipeline/` (`DecisionPipeline.evaluate()` — Strategy signal → optional Forecast → optional event-triggered AI Advisory → `DefaultDecisionPolicy` as the Signal Aggregator, reused not reimplemented, see `DECISIONS.md` ADR-032 → real `RiskEngine.evaluate()` as the mandatory gate, see ADR-033 → `DemoAccountService.place_order()` + deterministic stop-loss/take-profit bracket orders; every outcome persisted as an `ExecutionEvent` audit record) and `backend/app/orchestrator/` (`TradingOrchestrator` — continuous market polling, candle-close-triggered decision evaluation, a separate deterministic position-monitor loop, reconciliation, explicit `BotState` machine, `assert_demo_only()` triple-layered with the pre-existing `Settings.live_trading_enabled`/`RiskEngine` clamps). API at `/api/v1/orchestrator/bots`. **Critical safety tests pass**: `tests/security/test_orchestrator_demo_only.py` (structural AST checks + a full bot lifecycle with the shared HTTP transport monkeypatched to raise if called). No frontend dashboard, no WebSocket push, no multi-bot supervisor beyond a per-process registry, the two risk gates (`BasicDemoRiskGate`/`RiskEngine`) are still not unified — see `docs/autonomous-demo.md` §16 for the full list of what was deliberately scoped out of the much larger external task spec.
- Additionally implemented ahead of `ROADMAP.md`'s own ordering: CoinDCX WebSocket manager with reconnect/backoff state machine, rate limiter, circuit breaker, reusable async HTTP client, minimal read-only FastAPI endpoints, and a Next.js frontend (connection page, dashboard widgets, Demo Trading dashboard, Market Replay controls, Backtesting UI, Forecasting dashboard, Research Lab dashboard).
- [x] Phase 11 (Forward Testing — this session): `backend/app/forward_testing/` — `ForwardTestRunner`, real-time, DEMO-ONLY paper trading through the *existing, unmodified* Decision Pipeline → Risk Engine → Demo Execution stack, fed real-(polled)-time market data via the existing `MarketPoller`. DB-persisted, restart-recoverable session state (`ForwardTestSession` — the one durability gap `TradingOrchestrator`'s in-process-only bot registry had). Full decision journal (every outcome, traded or not, incl. `STALE_MARKET_DATA`/`INSUFFICIENT_CONFIDENCE`), rolling metrics (24h/7d/30d, sample-size-aware, market/strategy-scoped), reconciliation (auto-halt on CRITICAL), drift detection (auto-halt on severe degradation), forward-vs-backtest divergence flagging. A new, minimal Readiness Engine (`backend/app/readiness/`) — 11 gates, never defaults missing evidence to PASS — **did not exist anywhere in this repository before this session**, see `DECISIONS.md` ADR-034 (which also documents a discrepancy: the task assumed a Readiness Engine and `docs/decision-pipeline.md` already existed; neither did, on any branch). API at `/api/v1/forward-testing/*`; dashboard at `/forward-testing` (verified against a real running session in a real browser). **Critical safety tests pass**: `tests/security/test_forward_testing_demo_only.py` (structural + behavioral, mirroring `test_orchestrator_demo_only.py`'s pattern). 35 new tests, 917/917 backend tests pass. Full design: `docs/forward-testing.md`. **Deliberately not built**: automated Live-eligibility promotion policy, external alert delivery, per-session persisted LLM cost, PDF export, distributed session control — see `docs/forward-testing.md` §16.
- [x] Cross-Cutting: Research & Evaluation Laboratory (built across two prior sessions, reconciled onto one trunk and extended this session, external task label "Phase 12"; does not map onto any single repo `ROADMAP.md` phase — see `DECISIONS.md` ADR-032, ADR-037, ADR-038): `backend/app/research/` — a self-contained ablation/evaluation harness that **reuses** every existing component (Strategy Engine, Forecasting, AI Advisory, Risk Engine, `app.backtesting`'s execution/metrics, and the real Forward Testing/Readiness Engine above) rather than duplicating any of it. Implements: an ablation ladder (A baseline → B strategy → C strategy+forecast → D strategy+LLM → E strategy+forecast+LLM → F full-risk-controlled), chronological temporal splitting + expanding/rolling walk-forward evaluation, no-look-ahead-by-construction (three independent layers, see `docs/research-lab.md` §3), 5 baseline strategies run through the identical execution machinery as real strategies, extended metrics (drawdown episodes/tail risk/trade distribution/profit concentration/exposure), Monte Carlo + bootstrap uncertainty estimation, parameter sensitivity with a `FRAGILE_PARAMETER_REGION` flag, an opt-in train/validation/test generalization check feeding a real `OVERFITTING` flag (this session — kept distinct from `FRAGILE_PARAMETER_REGION`, a genuinely different concept), LLM cost tracking feeding a `LOW_INCREMENTAL_VALUE` flag (this session), a research-warnings engine (survivorship bias disclosed unconditionally; insufficient-sample/overfitting/multiple-testing/profit-concentration/backtest-forward-divergence/fragile-parameter-region/low-incremental-value/regression flagged when detected — never hidden), a DB-backed experiment registry (`dataset_versions`/`experiments`/`experiment_runs`/`experiment_metrics`/`experiment_trades`/`experiment_equity_points`/`experiment_warnings`/`experiment_artifacts`, migration `0005`) with immutable-once-started config and a reproducibility fingerprint, a `StrategyCandidate` human-approval workflow (migration `0006`, this session — `APPROVED_FOR_DEMO` reachable through exactly one function, requiring auth + a non-empty justification; nothing reaches it automatically), risk-adjusted ranking (never by return alone), a report generator (JSON/CSV/HTML, with a language-discipline guard against "predicts the market"/"guaranteed profit"/"LLM caused X% improvement"-style claims), a CLI (`python -m app.research.cli`), API routes (`/api/v1/research/*`, including `/stats` and `/candidates*` this session), version-controlled experiment configs (`experiments/*.yaml`), and a dashboard (`/research`, with a "Strategy Candidates" panel this session). **Critical safety tests pass**: `tests/security/test_research_isolation.py` (no exchange/credential/live-execution import, `ExperimentConfig` structurally cannot authorize >100% capital deployment, no-automatic-promotion AST proof) plus the task-spec-named CRITICAL tests (leakage, deterministic-synthetic-market backtest, fee, slippage, drawdown, reproducibility, poor-out-of-sample-generalization, overfitting, ablation-cost, no-automatic-promotion — `tests/integration/test_research_critical.py`, `tests/unit/research/test_metrics_ext.py`, and the new Phase 12 test files listed in `TESTING.md` §10). Reads real `ForwardTestSession`/`ReadinessEvidence` rows as evidence via a new `research_validation` readiness gate and via `drift.py::pull_real_forward_metrics` — `drift.py` still falls back to the most recent walk-forward out-of-sample window as an explicitly-labeled proxy only when no forward-test evidence exists for that strategy. **1008/1008 backend tests pass.** See `docs/research-lab.md` for full design and known limitations.

### Explicitly NOT done (do not assume otherwise)
- No real exchange order placement, cancellation, or any money-moving capability exists anywhere in the codebase — `LIVE_TRADING_ENABLED` is hard-clamped `False` in code, not just config (`app/core/config.py`); `LiveExecutionEngine` raises unconditionally and imports nothing exchange-related. The Forecasting layer (Phase 8) cannot reach this path either — see `tests/security/test_forecasting_isolation.py`.
- The Risk Engine (Phase 5, above) is not yet DB/exchange-backed, not unified with `BasicDemoRiskGate`, and not wired as a mandatory gate in front of `DemoAccountService`'s order-placement path. No Portfolio/Analytics Service, no Notifications, no Observability — remaining pending phases of `ROADMAP.md`. (Decision Pipeline/AI Advisory/Forward Testing are now done — see §3 above; this line is a stale carryover from an earlier session and left uncorrected beyond this note, per "don't restructure unrelated docs as a side effect.")
- Automated demo order placement now exists (Phase 10, above) via `TradingOrchestrator`/`DecisionPipeline`, but no bot is started automatically — every bot begins `STOPPED` and requires an explicit `POST /bots/{id}/start`. `ForecastAwareStrategy` (Phase 8) is not used by the orchestrator directly — the Decision Pipeline calls `ForecastingService` and applies its own combination logic instead; the two are separate, not unified.
- The AI Advisory layer (Phase 9) still has no persistence and its API is unauthenticated; the Decision Pipeline builds real `DecisionEvidence` from live signal/forecast/portfolio/risk data (an improvement over the hand-supplied-only path), but AI Advisory itself is not wired into any orchestrator by default (`ai_engine=None` unless explicitly injected — see `docs/autonomous-demo.md` §6). It can only ever suggest, never trigger, an order — see `ARCHITECTURE.md` §9.4 and `DECISIONS.md` ADR-004.
- The Risk Engine and `BasicDemoRiskGate` are still two separate gates, not unified into one (`DECISIONS.md` ADR-033) — the Decision Pipeline runs the full `RiskEngine` upstream of `DemoAccountService.place_order`, which still separately runs `BasicDemoRiskGate` internally.
- No frontend dashboard, no WebSocket/SSE push, no external alerting integrations, no multi-bot supervisor beyond a per-process registry, no experiment-immutability tracking — see `docs/autonomous-demo.md` §16 for the full list.
- No RBAC, MFA, or refresh-token rotation/revocation — see `DECISIONS.md` ADR-023.
- CoinDCX WebSocket channel/event names are best-effort, not doc-verified — see `DECISIONS.md` ADR-009/ADR-013.
- CoinDCX's real fee schedule is unverified — `app/execution/fees.py`'s default rate is a documented placeholder, not CoinDCX's actual published rate. See `DECISIONS.md` ADR-016.
- No vectorized backtest mode — only event-driven (bar-by-bar) backtesting exists.
- No unified strategy config storage — reference strategies are configured per-request, not persisted.
- Chronos-Bolt's actual CPU latency/memory/trading-value numbers are unmeasured in this repo — `chronos-forecasting`/`torch` are an optional dependency never installed against real network access in this sandbox; see `docs/model-selection.md` §9 and `DECISIONS.md` ADR-028.

### Pending Phases
See `ROADMAP.md` for the full phase breakdown with objectives, deliverables, dependencies, acceptance criteria, and effort estimates. At a glance, in order:
1. Foundations — **partially done, see above**
2. Exchange Integration Layer (abstract adapter + CoinDCX) — **done**
3. Market Data & Storage — **done**
4. Strategy Engine & Technical Indicators — **done**
5. Risk Engine — **real, now genuinely gating every Decision-Pipeline-originated order (this session), but not yet DB-backed and not unified with `BasicDemoRiskGate` — see above and `DECISIONS.md` ADR-033**
6. Execution Engine & Demo Trading — **done**
7. Backtesting Engine — **done** (incl. Market Replay)
8. Forecasting Models — **done**
9. AI Advisory Layer (Claude integration) — **standalone module, merged onto trunk; not wired into the orchestrator by default — see above**
10. Decision Pipeline (signal aggregation) — **done this session — see above and `docs/autonomous-demo.md`**
11. Forward Testing — **done this session** (`ForwardTestRunner`, new Readiness Engine, dashboard — see §3 above and `docs/forward-testing.md`); no automated Live-eligibility promotion-policy workflow yet (deliberate — see `docs/forward-testing.md` §16)
12. Live Trading enablement
13. Portfolio Management & Analytics
14. Frontend Dashboard
15. Notifications & Alerting
16. Observability
17. Security Hardening & Audit
18. Production Deployment
19. Documentation finalization

## 4. Coding Standards

*(In effect now — enforced via `black`/`isort`/`ruff`/`mypy`/`eslint`/`tsc`, both locally and in CI (`.github/workflows/ci.yml`, from the consolidated Phase 1 scaffold — see `DECISIONS.md` ADR-020/ADR-021).)*

- **Language/runtime:** Python 3.11+ in this dev environment (3.12+ is the target per original spec; `backend/pyproject.toml` currently declares `>=3.11` for practical compatibility with the available toolchain — revisit when the deployment target is finalized) for backend, TypeScript (strict mode) for frontend.
- **Style:** `black` + `isort` + `ruff` for Python; `eslint` (`next lint`) for TypeScript. Configured in `backend/pyproject.toml` and `frontend/.eslintrc.json`; not yet wired into pre-commit hooks or CI.
- **Typing:** Full type hints on all Python function signatures; `mypy` clean against `backend/app/` (gradual-strict — see `backend/pyproject.toml [tool.mypy]`, not `--strict` yet). TypeScript `strict: true` in `frontend/tsconfig.json`.
- **Architecture layering:** Respect the dependency direction in `ARCHITECTURE.md` §4. Domain layer (`domain/`) never imports from `api/`, `repositories/`, or `adapters/`.
- **No exchange-specific logic outside `exchanges/<exchange_name>/`.** If you catch yourself writing a CoinDCX-specific `if` anywhere else, stop and move it into the adapter.
- **No trade execution shortcuts.** Nothing may call an exchange adapter's `place_order` except the Execution Engine, and the Execution Engine only accepts input that has passed the Risk Engine gate.
- **Every feature ships with:** logging (structured, see below), tests (unit + integration as appropriate), and documentation (docstrings + updates to the relevant root-level `.md` file).
- **Logging:** structured JSON logs (`structlog` or equivalent), one logger per module, no `print()` in application code. Trading-relevant events (decisions, orders, risk breaches) always log at `INFO` or higher with correlation/request IDs.
- **Secrets:** never hardcoded, never committed. Loaded via environment variables / secrets manager only. See `SECURITY.md`.
- **Commits:** small, scoped, descriptive. Conventional-commit-style prefixes recommended (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`) but not yet enforced by tooling — revisit in Phase 1.

## 5. Naming Conventions

- **Python:** `snake_case` for functions/variables/modules, `PascalCase` for classes, `UPPER_SNAKE_CASE` for constants. Interfaces/protocols prefixed `I` only where it materially aids readability (e.g. `IExchangeAdapter`) — do not blanket-apply.
- **TypeScript/React:** `camelCase` for variables/functions, `PascalCase` for components and types, files for components in `PascalCase.tsx`, hooks prefixed `use`.
- **Database:** tables `snake_case`, plural (`orders`, `strategy_configs`); primary keys `id`; foreign keys `<referenced_table_singular>_id`; timestamps `created_at` / `updated_at` (UTC, `timestamptz`).
- **API routes:** versioned, `kebab-case`, plural nouns: `/api/v1/strategies`, `/api/v1/orders`.
- **Domain models vs DB models:** Pydantic domain/schema models are suffixed by role where ambiguity exists (`OrderRequest`, `OrderResult`), not decorated with a generic `DTO`/`Model` suffix.
- **Config/env vars:** `UPPER_SNAKE_CASE`, namespaced by concern (`DB_*`, `REDIS_*`, `COINDCX_*`, `CLAUDE_*`, `RISK_*`).

## 6. Folder Structure

Target structure for Phase 1 onward (not yet created):

```
crypto-trader/
├── backend/
│   ├── app/
│   │   ├── api/                  # FastAPI routers (v1, versioned)
│   │   ├── core/                 # config, security, logging, startup
│   │   ├── domain/                # entities, value objects, pure business rules
│   │   ├── services/               # use-case orchestration
│   │   ├── repositories/           # persistence, hides SQLAlchemy
│   │   ├── exchanges/               # IExchangeAdapter + per-exchange implementations
│   │   │   ├── base.py
│   │   │   └── coindcx/
│   │   ├── strategies/              # IStrategy implementations + indicator library
│   │   ├── forecasting/             # model inference service, model registry client
│   │   ├── ai_advisory/             # Claude integration (advisory only)
│   │   ├── decision_pipeline/       # signal aggregator, TradeDecision
│   │   ├── risk/                    # risk engine
│   │   ├── execution/               # OMS, simulated + live execution adapters
│   │   ├── portfolio/               # positions, PnL, reconciliation
│   │   ├── backtesting/             # backtest runner
│   │   ├── forward_testing/         # forward-test runner
│   │   ├── analytics/               # performance metrics
│   │   ├── notifications/           # alerting
│   │   ├── db/                      # SQLAlchemy models, Alembic migrations
│   │   └── main.py
│   └── tests/
│       ├── unit/
│       ├── integration/
│       └── fixtures/
├── frontend/
│   ├── src/
│   └── tests/
├── infra/
│   ├── docker/
│   ├── k8s/
│   └── ci/
├── scripts/
├── CLAUDE.md
├── PROJECT_CONTEXT.md
├── ARCHITECTURE.md
├── TASKS.md
├── CHANGELOG.md
├── README.md
├── DECISIONS.md
├── ROADMAP.md
├── SECURITY.md
├── RISK_ENGINE.md
├── API_REFERENCE.md
├── DATABASE.md
├── DEPLOYMENT.md
├── TESTING.md
└── CONTRIBUTING.md
```

**Actual status of this structure after the branch consolidation (`DECISIONS.md` ADR-020) + Phases 8/9/11:** `backend/app/{api,core,domain,exchanges,services,db}`, `strategies/`, `risk/`, `execution/`, `portfolio/`, `backtesting/`, `events/`, `forecasting/`, `ai_advisory/`, `research/` all exist and are populated; `backend/tests/{unit,integration,fixtures,security}` exist and are populated (911/911 passing as of this session — re-verify actual count after further changes). `exchanges/` has `base.py`, `registry.py`, `coindcx/`, `mock/` as designed. `strategies/` contains a **real** engine (indicators, feature pipeline, regime detection, 5 reference strategies, ensemble, filters, backtest runner) alongside the original `interface.py` boundary stub. `risk/` contains **both** `interface.py` (`BasicDemoRiskGate`, the gate actually wired into `DemoExecutionEngine`) and the fuller `pipeline.py::RiskEngine` (merged this trunk's prior session) — the two remain not-yet-unified, per `DECISIONS.md` ADR-019/ADR-030; do not mistake `strategies/`/`forecasting/`'s completion for that unification. `forecasting/` (Phase 8) contains the `ForecastModel` interface, the selected Chronos-Bolt adapter (optional dependency), 4 statistical baselines, input pipeline, registry/cache/health, evaluation/calibration, `ForecastAwareStrategy`, storage, and its own `security_guard.py` — see §3/§10 and `docs/model-selection.md`. `ai_advisory/` (Phase 9) contains the evidence packet, provider abstraction, prompts/validator, cache/rate-limit/budget guard, trigger system, decision policy, audit trail — see `docs/llm-architecture.md`. `research/` (this session, external label "Phase 11" — see `DECISIONS.md` ADR-032) contains the ablation/evaluation harness — see `docs/research-lab.md`. `decision_pipeline/`, `forward_testing/`, `analytics/`, `notifications/` still do **not** exist — they belong to later, unstarted phases and must not be stubbed out speculatively (the Research Lab's own `research/pipeline.py` is a research-only wiring of existing components, not a preview implementation of the future Decision Pipeline). `frontend/src/app/` has `demo/`, `demo/[id]/`, `demo/[id]/replay/`, `demo/backtests/`, `dashboard/`, `exchange/`, `forecasting/`, `research/`, `research/[id]/`; still no state-management library wired in (not needed at this scale). `infra/docker/`, `scripts/`, and root `docker-compose.yml`/`docker-compose.prod.yml` exist (from the consolidated Phase 1 scaffold) — Docker images are config-validated but not build-verified in this sandbox (no Docker daemon).

## 7. How to Continue Development

1. **Read `CLAUDE.md` (this file) first**, then `PROJECT_CONTEXT.md` for the current snapshot, then `TASKS.md` for the active task list.
2. **Check `DECISIONS.md`** before making any architectural choice that isn't already settled — either follow the existing decision or propose a new one there before implementing.
3. **Never start a phase before its dependencies (in `ROADMAP.md`) are done.** Foundations before adapters, adapters before strategy/risk/execution, all of those before Live trading.
4. **Analyse existing code before changing it.** Never rewrite working code unless necessary; never delete files unless instructed; preserve backwards compatibility; never duplicate logic that belongs in a shared module.
5. **After every completed task:** run tests, verify the build, update the relevant documentation (this file, `PROJECT_CONTEXT.md`, `CHANGELOG.md`, and any topic-specific doc affected), then commit with a clear message. See `CONTRIBUTING.md` and `TESTING.md`.
6. **Update `TASKS.md`** — move completed items, add newly discovered ones, keep it truthful.
7. **When in doubt about scope, stop and ask** rather than guessing — especially for anything touching Live trading, real funds, or exchange credentials.

## 8. Important Design Decisions

See `DECISIONS.md` for the full log. Decisions already locked in during planning:
- Exchange abstraction via `IExchangeAdapter` Protocol/ABC; CoinDCX is the first and only Phase-1 implementation.
- Claude is advisory-only and optional in the Decision Pipeline; never a direct order trigger.
- Risk Engine is a mandatory, non-bypassable gate on every trade decision, in every mode (Demo/Forward-Test/Live).
- Backtesting, Forward Testing, and Live Trading all run through the *same* Decision Pipeline and Risk Engine code — only the Execution Adapter differs.
- PostgreSQL + TimescaleDB for storage; Redis for cache/queue.
- Python/FastAPI backend, React/Next.js/TypeScript frontend.

Decisions still open (to be resolved before the relevant phase starts): background job framework (Celery vs Arq — relevant now for an async backtest job queue; `POST /api/v1/backtests` currently runs synchronously), model registry tooling (MLflow vs simpler artifact versioning) for Forecasting, exact signal-aggregation weighting formula, frontend state-management library, container orchestration target for production.

## 9. Known Issues

- Nine phase branches were developed independently and never merged until a prior session consolidated six of them; this session merged in the remaining two (external labels "Phase 9" the Risk Engine, and "Phase 8" the AI Advisory layer) — see `DECISIONS.md` ADR-020/ADR-030/ADR-031. `phase-3-auth-vault`'s fuller RBAC/refresh-rotation auth and `core-domain-database`'s fuller DB schema (portfolio/risk/notifications/analytics/audit/journal/watchlist/ai/system) were surveyed but not deep-merged (ADR-023) — they exist only on their own now-superseded branches, not in this codebase.
- The Risk Engine (`app/risk/`) has no persistence, no auth, no real Portfolio Service, and no live order-book/liquidity/correlation data feed by design — see `docs/risk-engine.md` §15 "Known Limitations" for the full list (whole-engine lock rather than sharded, no trailing-stop monitoring job). It now genuinely gates every `DecisionPipeline`-originated order (this session — see `docs/autonomous-demo.md` §3.2), but is still a second gate alongside `BasicDemoRiskGate`, not unified into one — see `DECISIONS.md` ADR-033.
- The AI Advisory / LLM Market Intelligence Engine (`app/ai_advisory/`) has no persistence and no auth. `DecisionPipeline` now builds real `DecisionEvidence` from live signal/forecast/risk data when AI Advisory is enabled for a bot, but no bot has it enabled by default (`ai_engine=None` unless explicitly injected) — see `docs/autonomous-demo.md` §6.
- The Strategy Engine (Phase 4) and Backtesting Engine (Phase 7) each have their **own independent backtest runner** (`app/strategies/backtest.py`'s `run_backtest` vs `app/backtesting/`'s `BacktestRunner`/`MarketReplayEngine`) — they were built in separate sessions against separate `Candle` types (ADR-024) and are not yet unified. The Decision Pipeline (this session) uses neither directly — it evaluates live/polled candles, not historical replay — so this still needs a deliberate resolution before either runner is reused for Decision-Pipeline-driven backtesting.
- The Autonomous Demo Trading Orchestrator (`app/orchestrator/`, `app/decision_pipeline/`, this session) has no frontend dashboard, no WebSocket/SSE push, no external alerting, no multi-bot supervisor beyond a per-process registry, and a benign aiosqlite/asyncio test-teardown warning can occasionally appear when the full suite runs (traced, not fixed — doesn't affect correctness) — see `docs/autonomous-demo.md` §16 for the full list.
- CoinDCX WebSocket channel/event names (`app/exchanges/coindcx/constants.py::WS_EVENT_*`) are best-effort, not verified against live docs (`docs.coindcx.com`/`coindcx.com` are blocked in this environment's network egress policy) — see `DECISIONS.md` ADR-009. Verify against live docs before depending on real-time streams in production.
- `npm audit` reports several Next.js advisories with fixes only on the 16.x line; frontend is pinned to `next@14.2.35` (latest 14.x patch) as an interim measure — see `DECISIONS.md` ADR-014.
- No RBAC/MFA/refresh-token revocation exists yet (`DECISIONS.md` ADR-011, ADR-023) — every authenticated user has implicit `trader`-equivalent access to only their own account's data, but there's no role differentiation.
- Docker images (`infra/docker/{backend,frontend}/Dockerfile`) and `docker-compose.yml`/`docker-compose.prod.yml` are config-validated (`docker compose config`) but not build-verified — no Docker daemon is available in this session's sandbox. Run an actual `docker build`/`docker compose up` before relying on them.
- `Settings.LIVE_TRADING_ENABLED` env field exists per the task's literal requirement but is intentionally never read for gating — `Settings.live_trading_enabled` (the property actually used) hard-returns `False`. Don't "simplify" this by making the property just return the field — that removes the defense-in-depth clamp deliberately, see `app/core/config.py`.
- `app/execution/fees.py`'s default fee rate (10bps/10bps) is an explicitly documented placeholder, not CoinDCX's verified published schedule — same network-access constraint as the WebSocket item above. See `DECISIONS.md` ADR-016.
- `BasicDemoRiskGate` (`app/risk/interface.py`) is **not** the Risk Engine `RISK_ENGINE.md` specifies — it only enforces a Demo Account's own configured account-level limits. Don't mistake its existence for Phase 5 being complete; see `DECISIONS.md` ADR-019.
- `chronos-forecasting`/`torch` (Phase 8's selected model dependency) are an *optional* extra (`pip install -e ".[forecasting]"`), not installed by default or in CI — `app/forecasting/chronos_model.py`'s own tests skip via `pytest.importorskip` when absent. `huggingface.co` is blocked by this session's network egress policy (verified directly — see `docs/model-selection.md` §9), so no real weight download/inference against `amazon/chronos-bolt-small` has been exercised in this repo; the adapter's transformation logic is verified against a mocked pipeline shaped like the real `chronos-forecasting==2.3.1` API instead. A future session with Hugging Face Hub access should run it for real and record actual latency/memory numbers.
- `ForecastAwareStrategy` (`app/forecasting/trading_evaluation.py`) still exists and is tested but is a separate integration point from the Decision Pipeline, which calls `ForecastingService` and applies its own combination logic (`DefaultDecisionPolicy`) instead of `ForecastAwareStrategy`'s downgrade-only wrapper.
- **Repo branch fragmentation, now resolved for Research Lab (this session, Phase 12)**: two prior sessions each branched independently from the Decision Pipeline trunk (`phase-10-demo-trading-bsja1q`) — one building Forward Testing + the Readiness Engine (external "Phase 11"), the other building the Research Lab (external "Phase 11", a same-numbered but unrelated task brief — see `DECISIONS.md` ADR-034) — and neither branch was merged into the other. This session (external "Phase 12") merged both onto one trunk (`DECISIONS.md` ADR-035) so the Research Lab can read real `ForwardTestSession`/`ReadinessEvidence` rows instead of only its own walk-forward proxy. A separate, still-unmerged production-infra branch (external "Phase 12: Production infrastructure") remains fragmented — merge it in a future session only once its actual task needs it, following the same reconciliation approach as ADR-035.
- No `ReadinessEngine` existed anywhere in this repository before the Forward Testing session, despite being assumed to exist by that task brief — see `DECISIONS.md` ADR-034. The one built there (`backend/app/readiness/`) is new and minimal (11 gates, evidence-based, no promotion-policy automation on top of it).
- Forward Testing (`app/forward_testing/`) has no external alert delivery, no per-session persisted LLM cost, no PDF report export, and no distributed (multi-process) session control — see `docs/forward-testing.md` §16 for the full list.
- The Research Lab (`app/research/`, external label "Phase 12" this session, "Phase 11" originally — see `DECISIONS.md` ADR-032, ADR-035) has no object storage (reports are stored inline in Postgres) and no async job queue (experiment runs are synchronous, matching `POST /api/v1/backtests`'s existing convention). Its backtest/forward-divergence check now prefers real forward-test evidence when available and falls back to the walk-forward-window proxy only when none exists for that strategy. See `docs/research-lab.md` §11/§18.

## 10. Current TODO List

See `TASKS.md` for the authoritative, granular list. Most recent session (external "Phase 12"): merged the previously-fragmented Forward Testing (`app/forward_testing/`, `app/readiness/`) and Research Lab (`app/research/`) branches onto one trunk, then wired the Research Lab to read real `ForwardTestSession`/`ReadinessEvidence` rows as additional evidence, added the `StrategyCandidate` human-approval workflow, and closed the remaining gaps against the Phase 12 research-lab task brief (regression/low-incremental-value flags, multiple-testing tracking, statistical/Monte Carlo detail). See §3 above and `docs/research-lab.md` for the full design.

A prior session built Forward Testing / Paper Trading (`ROADMAP.md` Phase 11) on top of the Decision Pipeline trunk — `app/forward_testing/` (DB-persisted, restart-recoverable `ForwardTestSession`, real-time decision loop reusing `DecisionPipeline` unmodified, rolling metrics/reconciliation/drift/comparison) plus a new minimal Readiness Engine (`app/readiness/`, did not exist before). API at `/api/v1/forward-testing/*`; dashboard at `/forward-testing`. See `docs/forward-testing.md` for the full design and "Known Limitations" (no promotion-policy automation, no external alerting, and more).

An earlier session merged the two remaining independently-built branches onto the consolidated trunk (Risk Engine and AI Advisory) and built the Decision Pipeline / Autonomous Demo Trading Orchestrator (`ROADMAP.md` Phase 10, external task label "Phase 10") on top of that trunk: `app/decision_pipeline/` wires Strategy → Forecast → AI Advisory → Risk Engine → Demo Execution into one auditable `TradeDecision`; `app/orchestrator/` runs that continuously, DEMO-ONLY, via `TradingOrchestrator`. API at `/api/v1/orchestrator/bots`. See `docs/autonomous-demo.md` for that design. Recommended next steps, in order: (1) unify the two risk gates (`DECISIONS.md` ADR-033), (2) a general frontend dashboard beyond Demo/Forecasting/Forward-Testing/Research (`ROADMAP.md` Phase 14), (3) an automated Live-eligibility promotion-policy workflow on top of the Readiness Engine, (4) merge the still-fragmented production-infra branch onto this trunk once a session's actual task needs it. Only start any of these when explicitly instructed. Live trading (`ROADMAP.md` Phase 12) remains explicitly out of scope until separately, explicitly instructed.

## 11. How Future Claude Sessions Should Work

- Start by reading `CLAUDE.md` → `PROJECT_CONTEXT.md` → `TASKS.md`, in that order.
- Treat `ARCHITECTURE.md` and `DECISIONS.md` as binding unless the user explicitly asks to change them — and if you do change them, update the doc in the same commit as the code change.
- Do not write application code during a planning/documentation request. Do not skip documentation during an implementation request.
- Keep changes scoped to what was asked. Do not "improve" unrelated code or restructure folders as a side effect of an unrelated task.
- Every feature: logging + tests + docs, no exceptions, no "I'll add tests later."
- Prefer extending an existing module over creating a new one; prefer a new module over overloading an existing one with unrelated responsibility.
- Never place real API keys, secrets, or credentials in code, commits, or documentation examples — use placeholders (`<YOUR_API_KEY>`) consistently.
- After finishing a unit of work: run tests, verify the build, update docs, commit with a meaningful message — then stop and report, don't chain into unrelated follow-up work without checking in.
