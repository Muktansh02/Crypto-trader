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

**Phase: 2+3 in `ROADMAP.md` terms ("CoinDCX Integration & Real-Time Market Data Infrastructure") — substantially complete.** A minimal slice of Phase 1 (Foundations) was also implemented, out of necessity — see below.

Application code now exists under `backend/` (Python/FastAPI) and `frontend/` (Next.js/TypeScript). Read `PROJECT_CONTEXT.md` for the full current-state snapshot before continuing work.

### Completed Phases
- [x] Phase 0: Project planning, architecture design, and full documentation suite.
- [~] Phase 1 (Foundations) — **partial, minimal subset only**: repo scaffolding, config/secrets loading, structured logging, base DB schema for `users`/`accounts`/`exchange_credentials` only, minimal JWT auth (register/login, no MFA/RBAC/refresh-rotation). No CI/CD, no docker-compose, no pre-commit hooks yet. See `DECISIONS.md` ADR-011.
- [x] Phase 2 (Exchange Integration Layer): `ExchangeProvider` interface, `CoinDCXProvider` (REST, HMAC auth, error mapping), `MockExchangeProvider`, adapter registry, encrypted credential vault (envelope encryption).
- [x] Phase 3 (Market Data & Storage): `MarketDataService`, historical candle downloader (resumable, deduped, batched), `OrderBookStateManager`, `MarketHealthTracker`, TimescaleDB-hypertable-ready schema + retention policies, Redis hot-cache for ticker/order-book.
- Additionally implemented (ahead of `ROADMAP.md`'s own ordering, because the external task spec required them for Phase 4): CoinDCX WebSocket manager with reconnect/backoff state machine, rate limiter, circuit breaker, reusable async HTTP client, minimal read-only FastAPI endpoints, and a minimal Next.js frontend (connection page + dashboard widgets).

### Explicitly NOT done (do not assume otherwise)
- No order placement, cancellation, or any money-moving capability exists anywhere in the codebase — `LIVE_TRADING_ENABLED` is hard-clamped `False` in code, not just config (`app/core/config.py`).
- No Strategy Engine, Risk Engine, Decision Pipeline, Execution Engine, Backtesting, Forecasting, or AI Advisory — Phases 4 (repo-numbering)/5–12 of `ROADMAP.md`.
- No RBAC, MFA, refresh-token rotation/revocation, CI/CD pipeline, docker-compose, or pre-commit hooks — remaining Phase 1 scope.
- CoinDCX WebSocket channel/event names are best-effort, not doc-verified — see `DECISIONS.md` ADR-009/ADR-013.

### Pending Phases
See `ROADMAP.md` for the full phase breakdown with objectives, deliverables, dependencies, acceptance criteria, and effort estimates. At a glance, in order:
1. Foundations (repo scaffolding, CI/CD skeleton, config/secrets, base DB schema, auth) — **partially done, see above**
2. Exchange Integration Layer (abstract adapter + CoinDCX) — **done**
3. Market Data & Storage — **done**
4. Strategy Engine & Technical Indicators
5. Risk Engine
6. Execution Engine & Demo Trading
7. Backtesting Engine
8. Forecasting Models
9. AI Advisory Layer (Claude integration)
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

*(In effect now — enforced manually via `black`/`isort`/`ruff`/`mypy`/`eslint`/`tsc` run locally; CI enforcement is still pending, see §9/§10.)*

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

**Actual status of this structure as of Phase 2/3 completion:** `backend/app/{api,core,domain,exchanges,services,db}` and `backend/tests/{unit,integration,fixtures}` exist and are populated. `exchanges/` has `base.py`, `registry.py`, `coindcx/`, `mock/` as designed. `strategies/`, `forecasting/`, `ai_advisory/`, `decision_pipeline/`, `risk/`, `execution/`, `portfolio/`, `backtesting/`, `forward_testing/`, `analytics/`, `notifications/` do **not** exist yet — they belong to later phases and must not be stubbed out speculatively. `frontend/src/{app,components,lib}` exists with two pages (`/`, `/dashboard`, `/exchange`) and no state-management library wired in yet (not needed at this scale). `infra/`, `scripts/`, and root `docker-compose.yml` do **not** exist yet — remaining Phase 1 scope.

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

Decisions still open (to be resolved before the relevant phase starts): background job framework (Celery vs Arq), model registry tooling (MLflow vs simpler artifact versioning) for Forecasting, exact signal-aggregation weighting formula, frontend state-management library, container orchestration target for production.

## 9. Known Issues

- CoinDCX WebSocket channel/event names (`app/exchanges/coindcx/constants.py::WS_EVENT_*`) are best-effort, not verified against live docs (`docs.coindcx.com`/`coindcx.com` are blocked in this environment's network egress policy) — see `DECISIONS.md` ADR-009. Verify against live docs before depending on real-time streams in production.
- `npm audit` reports several Next.js advisories with fixes only on the 16.x line; frontend is pinned to `next@14.2.35` (latest 14.x patch) as an interim measure — see `DECISIONS.md` ADR-014.
- No RBAC/MFA/refresh-token revocation exists yet (`DECISIONS.md` ADR-011) — every authenticated user has implicit `trader`-equivalent access to only their own account's data, but there's no role differentiation.
- No CI pipeline, docker-compose, or pre-commit hooks exist yet — local dev requires manually creating a Python venv (`backend/requirements-dev.txt`) and running `npm install` in `frontend/`.
- `Settings.LIVE_TRADING_ENABLED` env field exists per the task's literal requirement but is intentionally never read for gating — `Settings.live_trading_enabled` (the property actually used) hard-returns `False`. Don't "simplify" this by making the property just return the field — that removes the defense-in-depth clamp deliberately, see `app/core/config.py`.

## 10. Current TODO List

See `TASKS.md` for the authoritative, granular list. Immediate next step: complete the remaining Phase 1 — Foundations scope (CI/CD, docker-compose, RBAC/MFA, pre-commit hooks) before starting Phase 4 (repo-numbering: Strategy Engine), per `ROADMAP.md`'s dependency ordering — only when explicitly instructed to start implementation.

## 11. How Future Claude Sessions Should Work

- Start by reading `CLAUDE.md` → `PROJECT_CONTEXT.md` → `TASKS.md`, in that order.
- Treat `ARCHITECTURE.md` and `DECISIONS.md` as binding unless the user explicitly asks to change them — and if you do change them, update the doc in the same commit as the code change.
- Do not write application code during a planning/documentation request. Do not skip documentation during an implementation request.
- Keep changes scoped to what was asked. Do not "improve" unrelated code or restructure folders as a side effect of an unrelated task.
- Every feature: logging + tests + docs, no exceptions, no "I'll add tests later."
- Prefer extending an existing module over creating a new one; prefer a new module over overloading an existing one with unrelated responsibility.
- Never place real API keys, secrets, or credentials in code, commits, or documentation examples — use placeholders (`<YOUR_API_KEY>`) consistently.
- After finishing a unit of work: run tests, verify the build, update docs, commit with a meaningful message — then stop and report, don't chain into unrelated follow-up work without checking in.
