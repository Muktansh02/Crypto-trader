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

**As of this session (consolidating the independent Phase 8 AI-advisory and Phase 9 risk-engine branches), the repository trunk spans all nine previously-independent phase branches.** Every session from Phase 1 onward had been developed on its own branch, forked from the Phase 0 docs-only commit, and never merged into another — see `DECISIONS.md` ADR-020/ADR-030/ADR-031 for the full discovery and consolidation record. **Do not assume this file's history is a simple linear progression** — it describes the current state of the consolidated trunk, not any one branch's own narrative.

**A later session (external task label "Phase 12": production infrastructure/deployment/reliability, still DEMO ONLY) added `backend/app/ops/` (operational-state gate, DB-backed heartbeat, supervised-restart watchdog, alerting), fail-fast startup config validation, admin auth on the Risk Engine's mutating endpoints, rate limiting, security headers, DB connection pooling/retry, backup/restore scripts, and expanded health/readiness reporting — see `DECISIONS.md` ADR-032 for why this does NOT correspond to `ROADMAP.md`'s own Phase 12 (Live Trading, still not started) and does NOT imply Phases 10/11 (Decision Pipeline/Forward Testing) are done.**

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
- Additionally implemented ahead of `ROADMAP.md`'s own ordering: CoinDCX WebSocket manager with reconnect/backoff state machine, rate limiter, circuit breaker, reusable async HTTP client, minimal read-only FastAPI endpoints, and a Next.js frontend (connection page, dashboard widgets, Demo Trading dashboard, Market Replay controls, Backtesting UI, Forecasting dashboard).
- [~] Phase 12 (external task label; "Production Infrastructure + Deployment + Reliability", DEMO ONLY) — **maps to `ROADMAP.md` Phases 15/16/18 plus hardening of 1/5/9, not `ROADMAP.md`'s own Phase 12 (Live Trading) — see `DECISIONS.md` ADR-032**: fail-fast startup config validation (`Settings.validate_startup_or_raise` — refuses to boot outside dev/test with placeholder secrets, wildcard CORS, or a sqlite `DATABASE_URL`), `DEMO_ONLY`/`MAINTENANCE_MODE`/`BOT_AUTOSTART` flags (`BOT_AUTOSTART` is wired but inert — no bot loop exists yet to read it), `app/ops/` (operational-state gate blocking new demo orders when `HALTED`/`MAINTENANCE`/`DEGRADED`, DB-persisted heartbeat, a generic supervised-restart watchdog proven against the heartbeat loop itself, an alerting abstraction with an optional Telegram/Discord webhook), a market-data-staleness gate in front of demo order placement (`DemoAccountService._raise_if_new_orders_blocked`), admin-JWT-auth on the Risk Engine's mutating endpoints (previously fully unauthenticated — a real gap, not a scope choice), server-side rate limiting + security headers middleware, DB connection pooling/retry (`app/db/base.py::wait_for_db`), expanded `/health/{ready,detailed,version}` endpoints, `scripts/{backup_db,restore_db}.sh`, Docker read-only-root-filesystem hardening, and a CI dependency-audit/secret-scan job. Alembic migrations `0001`–`0004` and a full backup/restore drill were verified against a **real PostgreSQL 16 instance** for the first time in this repo's history (previously sqlite-only — no Postgres was available in earlier sessions' sandboxes). No actual cloud deployment was performed (no provider credentials in this sandbox) — see `docs/production-demo-deployment.md` §9 for exactly what was and wasn't verified. See also `docs/disaster-recovery.md`, `docs/operations-runbook.md`.

### Explicitly NOT done (do not assume otherwise)
- No real exchange order placement, cancellation, or any money-moving capability exists anywhere in the codebase — `LIVE_TRADING_ENABLED` is hard-clamped `False` in code, not just config (`app/core/config.py`); `LiveExecutionEngine` raises unconditionally and imports nothing exchange-related. The Forecasting layer (Phase 8) cannot reach this path either — see `tests/security/test_forecasting_isolation.py`.
- The Risk Engine (Phase 5, above) is not yet DB/exchange-backed, not unified with `BasicDemoRiskGate`, and not wired as a mandatory gate in front of `DemoAccountService`'s order-placement path. No Decision Pipeline signal aggregation, no AI Advisory, no Forward Testing, no Portfolio/Analytics Service, no Notifications, no Observability — Phases 9–19 of `ROADMAP.md`.
- No automated forecast-or-strategy-driven demo order placement — no Decision Pipeline exists yet (Phase 10) to originate a trade from any signal source unattended; `ForecastAwareStrategy` exists and is tested but isn't wired into `DemoAccountService`'s order-placement path (orders are still placed manually via API/UI, or by a replay `on_bar` hook a caller supplies).
- The AI Advisory layer (Phase 9, above) requires a hand-supplied `DecisionEvidence` per call — it does not read real Strategy/Forecast/Risk output automatically, has no persistence, and its API is unauthenticated. It can only ever suggest, never trigger, an order — see `ARCHITECTURE.md` §9.4 and `DECISIONS.md` ADR-004.
- No RBAC, MFA, or refresh-token rotation/revocation — see `DECISIONS.md` ADR-023.
- CoinDCX WebSocket channel/event names are best-effort, not doc-verified — see `DECISIONS.md` ADR-009/ADR-013.
- CoinDCX's real fee schedule is unverified — `app/execution/fees.py`'s default rate is a documented placeholder, not CoinDCX's actual published rate. See `DECISIONS.md` ADR-016.
- No vectorized backtest mode — only event-driven (bar-by-bar) backtesting exists.
- No unified strategy config storage — reference strategies are configured per-request, not persisted.
- Chronos-Bolt's actual CPU latency/memory/trading-value numbers are unmeasured in this repo — `chronos-forecasting`/`torch` are an optional dependency never installed against real network access in this sandbox; see `docs/model-selection.md` §9 and `DECISIONS.md` ADR-028.
- The AI Advisory API (`/api/v1/ai/*`) remains fully unauthenticated — only the Risk Engine's mutating endpoints were gated behind auth this session (`DECISIONS.md` ADR-032); `ai_router.py` has no config-mutation endpoint to gate the same way (LLM config is env-var-only), and `/analyze` is rate-limited but not auth-gated. No RBAC exists anywhere — every authenticated user has the same implicit access.
- No autonomous bot loop exists to actually read `BOT_AUTOSTART`, and no admin HTTP endpoint exists to toggle `MAINTENANCE_MODE`/reset a `HALTED` operational state without a process restart — see `docs/operations-runbook.md` "Known limitations".

### Pending Phases
See `ROADMAP.md` for the full phase breakdown with objectives, deliverables, dependencies, acceptance criteria, and effort estimates. At a glance, in order:
1. Foundations — **partially done, see above**
2. Exchange Integration Layer (abstract adapter + CoinDCX) — **done**
3. Market Data & Storage — **done**
4. Strategy Engine & Technical Indicators — **done**
5. Risk Engine — **standalone module, merged onto trunk this session, not yet DB-backed or wired as a mandatory order-placement gate — see above**
6. Execution Engine & Demo Trading — **done**
7. Backtesting Engine — **done** (incl. Market Replay)
8. Forecasting Models — **done**
9. AI Advisory Layer (Claude integration) — **standalone module, merged onto trunk this session, not yet auth/persistence/real-evidence-backed — see above**
10. Decision Pipeline (signal aggregation)
11. Forward Testing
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

**Actual status of this structure after the branch consolidation (`DECISIONS.md` ADR-020) + Phase 8:** `backend/app/{api,core,domain,exchanges,services,db}`, `strategies/`, `risk/`, `execution/`, `portfolio/`, `backtesting/`, `events/`, `forecasting/` all exist and are populated; `backend/tests/{unit,integration,fixtures,security}` exist and are populated (600/600 passing). `exchanges/` has `base.py`, `registry.py`, `coindcx/`, `mock/` as designed. `strategies/` contains a **real** engine (indicators, feature pipeline, regime detection, 5 reference strategies, ensemble, filters, backtest runner) alongside the original `interface.py` boundary stub. `risk/` still contains **only** the integration-boundary interface — no full Risk Engine, per `DECISIONS.md` ADR-019; do not mistake `strategies/`/`forecasting/`'s completion for `risk/`'s. `forecasting/` (this session, Phase 8) contains the `ForecastModel` interface, the selected Chronos-Bolt adapter (optional dependency), 4 statistical baselines, input pipeline, registry/cache/health, evaluation/calibration, `ForecastAwareStrategy`, storage, and its own `security_guard.py` — see §3/§10 and `docs/model-selection.md`. `ai_advisory/`, `decision_pipeline/`, `forward_testing/`, `analytics/`, `notifications/` still do **not** exist — they belong to later phases and must not be stubbed out speculatively. `frontend/src/app/` has `demo/`, `demo/[id]/`, `demo/[id]/replay/`, `demo/backtests/`, `dashboard/`, `exchange/`, `forecasting/`; still no state-management library wired in (not needed at this scale). `infra/docker/`, `scripts/`, and root `docker-compose.yml`/`docker-compose.prod.yml` exist (from the consolidated Phase 1 scaffold) — Docker images are config-validated but not build-verified in this sandbox (no Docker daemon).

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
- The newly-merged Risk Engine (`app/risk/`) has no persistence, no auth, no real Portfolio Service, and no live order-book/liquidity/correlation data feed by design — see `docs/risk-engine.md` §15 "Known Limitations" for the full list (whole-engine lock rather than sharded, no trailing-stop monitoring job, no frontend). It is not yet wired as a mandatory gate in front of `DemoAccountService`'s order-placement path — that wiring is Decision Pipeline (repo Phase 10) scope.
- The newly-merged AI Advisory / LLM Market Intelligence Engine (`app/ai_advisory/`) has no persistence, no auth, no real Forecasting/Risk/Portfolio Service to source evidence from (a caller must hand-supply a complete `DecisionEvidence` packet per call), and no historical-simulation/backtest wiring by design — see `docs/llm-architecture.md` §16 "Known Limitations" for the full list.
- The Strategy Engine (Phase 4) and Backtesting Engine (Phase 7) each have their **own independent backtest runner** (`app/strategies/backtest.py`'s `run_backtest` vs `app/backtesting/`'s `BacktestRunner`/`MarketReplayEngine`) — they were built in separate sessions against separate `Candle` types (ADR-024) and are not yet unified. A future Decision Pipeline (repo Phase 10) or forecasting backtest integration should pick one deliberately rather than assume they're interchangeable.
- CoinDCX WebSocket channel/event names (`app/exchanges/coindcx/constants.py::WS_EVENT_*`) are best-effort, not verified against live docs (`docs.coindcx.com`/`coindcx.com` are blocked in this environment's network egress policy) — see `DECISIONS.md` ADR-009. Verify against live docs before depending on real-time streams in production.
- `npm audit` reports several Next.js advisories with fixes only on the 16.x line; frontend is pinned to `next@14.2.35` (latest 14.x patch) as an interim measure — see `DECISIONS.md` ADR-014.
- No RBAC/MFA/refresh-token revocation exists yet (`DECISIONS.md` ADR-011, ADR-023) — every authenticated user has implicit `trader`-equivalent access to only their own account's data, but there's no role differentiation.
- Docker images (`infra/docker/{backend,frontend}/Dockerfile`) and `docker-compose.yml`/`docker-compose.prod.yml` are config-validated (`docker compose config`, re-verified this session after adding `read_only`/`tmpfs` hardening) but still not build-verified — no Docker daemon is available in this session's sandbox either (CI's `docker-build` job does build them for real, on GitHub-hosted runners). Run an actual `docker build`/`docker compose up` locally before relying on the images outside CI.
- Found and fixed this session (`DECISIONS.md` ADR-032): `docker-compose.yml`'s dev `CREDENTIAL_VAULT_MASTER_KEY` placeholder was not a syntactically valid Fernet key — the API container would have crashed on boot (`CredentialVault.__init__` calls `Fernet(key)` unconditionally) had anyone ever actually run `docker compose up` against it, which nobody had, since no session before this one had Docker daemon access to try. Same root cause required fixing the CI backend-test job's `CREDENTIAL_VAULT_MASTER_KEY` env value once a test module started actually running the app's lifespan instead of only importing it.
- `Settings.LIVE_TRADING_ENABLED` env field exists per the task's literal requirement but is intentionally never read for gating — `Settings.live_trading_enabled` (the property actually used) hard-returns `False`. Don't "simplify" this by making the property just return the field — that removes the defense-in-depth clamp deliberately, see `app/core/config.py`.
- `app/execution/fees.py`'s default fee rate (10bps/10bps) is an explicitly documented placeholder, not CoinDCX's verified published schedule — same network-access constraint as the WebSocket item above. See `DECISIONS.md` ADR-016.
- `BasicDemoRiskGate` (`app/risk/interface.py`) is **not** the Risk Engine `RISK_ENGINE.md` specifies — it only enforces a Demo Account's own configured account-level limits. Don't mistake its existence for Phase 5 being complete; see `DECISIONS.md` ADR-019.
- `chronos-forecasting`/`torch` (Phase 8's selected model dependency) are an *optional* extra (`pip install -e ".[forecasting]"`), not installed by default or in CI — `app/forecasting/chronos_model.py`'s own tests skip via `pytest.importorskip` when absent. `huggingface.co` is blocked by this session's network egress policy (verified directly — see `docs/model-selection.md` §9), so no real weight download/inference against `amazon/chronos-bolt-small` has been exercised in this repo; the adapter's transformation logic is verified against a mocked pipeline shaped like the real `chronos-forecasting==2.3.1` API instead. A future session with Hugging Face Hub access should run it for real and record actual latency/memory numbers.
- `ForecastAwareStrategy` (`app/forecasting/trading_evaluation.py`) exists and is tested but is not wired into any automated order-placement path — no Decision Pipeline exists yet (repo Phase 10) to originate a trade from a signal source unattended, forecast or strategy alike.
- `app/ops/` (this session, external "Phase 12") is in-memory/single-process throughout (`SystemStateService`, the rate limiter, the alert service's in-memory ring buffer) — not safe to run as multiple API replicas behind a load balancer without a shared-state backend (Redis) for these. `SystemStateService` does not persist across a restart (it re-initializes to `NORMAL`/`MAINTENANCE` from config, never remembers a pre-crash `HALTED`) — see `docs/disaster-recovery.md`.
- No admin HTTP endpoint exists yet to toggle `MAINTENANCE_MODE` or reset a `HALTED` operational state without a full process restart — see `docs/operations-runbook.md` "Known limitations".
- `pip-audit`/`npm audit` (added to CI this session) both report real outstanding advisories — backend: aiohttp/cryptography/starlette/pyjwt/python-multipart/python-socketio all have newer patched versions available; frontend: 11 advisories (1 critical) rooted in the already-tracked Next.js 14.x pin (`DECISIONS.md` ADR-014). Neither was mass-upgraded this session per `CLAUDE.md` §11 ("do not blindly upgrade everything") — both CI steps are advisory-only (non-blocking) for now; a deliberate, tested upgrade pass is `ROADMAP.md` Phase 17 (Security Hardening) scope.

## 10. Current TODO List

See `TASKS.md` for the authoritative, granular list. This session merged the two remaining independently-built branches onto the consolidated trunk: the Risk Engine (external label "Phase 9"; `ROADMAP.md` Phase 5 — position sizing, capital reservation, exposure/drawdown/daily-loss circuit breakers, emergency stop, kill switch, audit logging, mounted at `/api/v1/risk`) and the AI Advisory / LLM Market Intelligence layer (external label "Phase 8"; `ROADMAP.md` Phase 9 — evidence packet, versioned prompts, OpenRouter provider with offline mock default, decision caching/rate-limiting/budget guards, event-driven triggers, audit trail, mounted at `/api/v1/ai`). See §3 above, `PROJECT_CONTEXT.md`, `docs/risk-engine.md`, and `docs/llm-architecture.md` for what this session added. All nine previously-fragmented phase branches are now on one trunk — see `DECISIONS.md` ADR-020/ADR-030/ADR-031.

A later session (external label "Phase 12": production infrastructure/deployment/reliability, DEMO ONLY — see `DECISIONS.md` ADR-032) added `app/ops/` (operational-state gate, heartbeat, watchdog, alerting), fail-fast startup config validation, admin auth on the Risk Engine's mutating endpoints, rate limiting/security headers, DB pooling/retry, backup/restore scripts, expanded health endpoints, and Docker/CI hardening — see `docs/production-demo-deployment.md`, `docs/disaster-recovery.md`, `docs/operations-runbook.md`. **This did not touch the Decision Pipeline gap** — the next real gap remains the Decision Pipeline (`ROADMAP.md` Phase 10): today, Strategy/Forecasting/Risk/AI-Advisory are each independently reachable and testable, but none of them are wired together into one automated flow, and the Risk Engine is not yet the mandatory gate in front of `DemoAccountService`'s order-placement path. Only start Phase 10 (or any further phase) when explicitly instructed.

## 11. How Future Claude Sessions Should Work

- Start by reading `CLAUDE.md` → `PROJECT_CONTEXT.md` → `TASKS.md`, in that order.
- Treat `ARCHITECTURE.md` and `DECISIONS.md` as binding unless the user explicitly asks to change them — and if you do change them, update the doc in the same commit as the code change.
- Do not write application code during a planning/documentation request. Do not skip documentation during an implementation request.
- Keep changes scoped to what was asked. Do not "improve" unrelated code or restructure folders as a side effect of an unrelated task.
- Every feature: logging + tests + docs, no exceptions, no "I'll add tests later."
- Prefer extending an existing module over creating a new one; prefer a new module over overloading an existing one with unrelated responsibility.
- Never place real API keys, secrets, or credentials in code, commits, or documentation examples — use placeholders (`<YOUR_API_KEY>`) consistently.
- After finishing a unit of work: run tests, verify the build, update docs, commit with a meaningful message — then stop and report, don't chain into unrelated follow-up work without checking in.
