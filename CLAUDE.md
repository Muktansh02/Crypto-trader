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

**Phase: 1 — Foundations, Stage A (Project Scaffold) complete; Stage B (Authentication & Base Schema) not started.**

No business logic, no ORM models/tables, no auth, and no frontend pages exist yet — by design, this stage was explicitly infrastructure-only (see `DECISIONS.md` ADR-014). The full app skeleton, however, now runs: FastAPI backend with a versioned, health-checked API; Next.js frontend; Postgres+Redis dev stack via Docker; CI.

### Completed Phases
- [x] Phase 0: Project planning, architecture design, and full documentation suite.
- [x] Phase 1 Stage A: Project scaffold — see `TASKS.md` for the full checklist. Backend (`backend/`): FastAPI app with `api/v1` router, `/api/v1/health` + `/api/v1/health/ready`, `pydantic-settings` config, structured JSON logging with daily rotation, global exception handlers + standard response envelope, async SQLAlchemy engine/session + Alembic wiring (zero tables), generic repository base. Frontend (`frontend/`): Next.js App Router + TypeScript strict + Tailwind, ESLint + Prettier, `@/*` absolute imports, modular `src/{components,config,hooks,lib,types}`, no pages beyond a placeholder root route. Docker: multi-stage `development`/`production` Dockerfiles for both services, `docker-compose.yml` (dev) + `docker-compose.prod.yml` (prod overlay). Testing: `pytest` + coverage (backend), `Vitest` + React Testing Library + coverage (frontend). CI: `.github/workflows/ci.yml` (lint, type-check, test, build, Docker build + compose validation).

### Pending Phases
See `ROADMAP.md` for the full phase breakdown with objectives, deliverables, dependencies, acceptance criteria, and effort estimates. At a glance, in order:
1. Foundations Stage B (JWT auth, RBAC scaffolding, `users`/`accounts`/`roles` schema — the remainder of the original Phase 1 scope)
2. Exchange Integration Layer (abstract adapter + CoinDCX)
3. Market Data & Storage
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

*(Enforced as of Phase 1 Stage A — CI runs all of the checks below on every PR.)*

- **Language/runtime:** Python 3.12+ for backend, TypeScript (strict mode) for frontend.
- **Style:** `black` + `isort` + `ruff` for Python; `eslint` + `prettier` for TypeScript. Enforced via pre-commit hooks and CI — no unformatted code merges.
- **Typing:** Full type hints on all Python function signatures; `mypy --strict` (or an equivalent gradual-strict configuration recorded in `DECISIONS.md`) run in CI. TypeScript `strict: true`.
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

As built in Phase 1 Stage A (modules marked `(empty)` exist as packages with no implementation yet — Stage B / Phase 2+ fill them in; nothing marked `(empty)` should be treated as "not planned", just "not yet"):

```
crypto-trader/
├── backend/
│   ├── app/
│   │   ├── api/v1/                 # FastAPI routers — router.py aggregates, health.py implemented
│   │   ├── core/                   # config.py, logging.py, exceptions.py, responses.py, middleware.py, redis.py
│   │   ├── domain/                 # (empty) entities, value objects, pure business rules
│   │   ├── repositories/           # base.py (generic repository pattern); no concrete repos yet
│   │   ├── db/                     # session.py, base.py (empty Base), migrations/ (Alembic, zero revisions)
│   │   └── main.py
│   ├── tests/
│   │   ├── unit/                   # test_health.py
│   │   ├── integration/            # (empty)
│   │   └── fixtures/                # (empty)
│   ├── alembic.ini
│   ├── pyproject.toml               # deps, ruff/black/isort/mypy/pytest config
│   └── .env.example
│   # Not yet created: services/, exchanges/, strategies/, forecasting/, ai_advisory/,
│   # decision_pipeline/, risk/, execution/, portfolio/, backtesting/, forward_testing/,
│   # analytics/, notifications/ — these land with the phases that need them (see ROADMAP.md).
├── frontend/
│   ├── src/
│   │   ├── app/                     # Next.js App Router — layout.tsx + placeholder root page only
│   │   ├── components/              # (empty)
│   │   ├── config/                  # env.ts (typed env access)
│   │   ├── hooks/                   # (empty)
│   │   ├── lib/                     # cn.ts (+ cn.test.ts)
│   │   └── types/                   # (empty)
│   ├── package.json
│   └── .env.example
├── infra/
│   └── docker/
│       ├── backend/Dockerfile        # multi-stage: development / production targets
│       └── frontend/Dockerfile       # multi-stage: development / production targets
│   # infra/k8s/ lands with Phase 18. There is no infra/ci/ — GitHub only discovers
│   # workflows under .github/workflows/ (see DECISIONS.md ADR-013).
├── .github/workflows/ci.yml
├── scripts/
│   └── bootstrap.sh                 # local dev environment setup
├── docker-compose.yml                # dev stack: api, frontend, postgres, redis
├── docker-compose.prod.yml           # production-target overlay
├── .pre-commit-config.yaml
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

Phase 1 Stage A additionally locked in (see `DECISIONS.md` ADR-009 through ADR-014): backend dependency management via `uv` + standard `pyproject.toml` (not Poetry); Hatchling as the build backend; the `APIResponse`/`APIError` standard response envelope; Docker images as single multi-stage files with `development`/`production` targets; CI workflows in `.github/workflows/` (not `infra/ci/`); Phase 1 split into Stage A (scaffold, done) and Stage B (auth/schema, next).

Decisions still open (to be resolved before the relevant phase starts): background job framework (Celery vs Arq — needed by Phase 3, not Phase 1), model registry tooling (MLflow vs simpler artifact versioning) for Forecasting, exact signal-aggregation weighting formula, frontend state-management library, container orchestration target for production.

## 9. Known Issues

None currently tracked. Two things worth a future session's attention, not bugs but incompleteness inherent to a scaffold-only stage: (1) `backend/app/api/v1/health.py`'s readiness check opens a fresh Redis client via `get_redis_client()` rather than reusing a shared connection pool wired through DI — fine at Phase 1 scale, revisit if/when a real Redis-dependent service lands. (2) No rate limiting or CORS origin hardening beyond the single configured dev origin — expected to be addressed alongside Phase 1 Stage B auth work. This section should track real defects once implementation begins in earnest — do not leave it stale out of laziness once there is something to record.

## 10. Current TODO List

See `TASKS.md` for the authoritative, granular list. Phase 1 Stage A (project scaffold) is complete. Immediate next step: **Phase 1 Stage B — Authentication & Base Schema** (JWT issuance/refresh, password hashing, RBAC scaffolding, `users`/`accounts`/`roles` Alembic migration), only when explicitly instructed to start implementation.

## 11. How Future Claude Sessions Should Work

- Start by reading `CLAUDE.md` → `PROJECT_CONTEXT.md` → `TASKS.md`, in that order.
- Treat `ARCHITECTURE.md` and `DECISIONS.md` as binding unless the user explicitly asks to change them — and if you do change them, update the doc in the same commit as the code change.
- Do not write application code during a planning/documentation request. Do not skip documentation during an implementation request.
- Keep changes scoped to what was asked. Do not "improve" unrelated code or restructure folders as a side effect of an unrelated task.
- Every feature: logging + tests + docs, no exceptions, no "I'll add tests later."
- Prefer extending an existing module over creating a new one; prefer a new module over overloading an existing one with unrelated responsibility.
- Never place real API keys, secrets, or credentials in code, commits, or documentation examples — use placeholders (`<YOUR_API_KEY>`) consistently.
- After finishing a unit of work: run tests, verify the build, update docs, commit with a meaningful message — then stop and report, don't chain into unrelated follow-up work without checking in.
