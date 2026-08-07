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

**Phase: Core Domain & Database — implemented.** (Note on numbering: the instruction that produced this work labeled it "Phase 2," but it does not match `ROADMAP.md`'s own Phase 2 — "Exchange Integration Layer." What was actually built is a superset of `ROADMAP.md` Phase 1's "base DB schema" item, expanded to the platform's full 35-entity domain model. See `PROJECT_CONTEXT.md` for the full explanation — do not assume "Phase 2" here means `ROADMAP.md` Phase 2.)

The complete business domain (35 entities across identity, exchange accounts, wallets, portfolio, market data, trading, strategy, risk, AI/forecasting, sessions/logs/audit, system config, analytics, journal, watchlists) is modeled, persisted, and tested. No exchange integration, trading logic, or AI advisory logic exists yet — those remain future phases per `ROADMAP.md`.

### Completed Phases
- [x] Phase 0: Project planning, architecture design, and full documentation suite.
- [x] Core Domain & Database: SQLAlchemy models, Alembic migrations, repository layer, DB service layer (pooling/transactions/retry), Pydantic domain schemas, 65 passing tests. See `DATABASE.md` for full detail.

### Pending Phases
See `ROADMAP.md` for the full phase breakdown with objectives, deliverables, dependencies, acceptance criteria, and effort estimates. At a glance, in order:
1. Foundations (repo scaffolding, CI/CD skeleton, config/secrets, base DB schema, auth)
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

*(To be enforced starting Phase 1 — no code exists yet, but these standards are locked in now so Phase 1 starts correctly.)*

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

Target structure for Phase 1 onward. `backend/app/{core,db,repositories,domain}` and `backend/tests` (marked ✅) are created and populated as of the Core Domain & Database work; everything else is still a target, not yet created:

```
crypto-trader/
├── backend/
│   ├── app/
│   │   ├── api/                  # FastAPI routers (v1, versioned) — not yet created
│   │   ├── core/                 # ✅ config.py, security.py, logging.py
│   │   ├── domain/                # ✅ schemas/ (Pydantic Create/Read pairs, 35 entities)
│   │   ├── services/               # use-case orchestration — not yet created
│   │   ├── repositories/           # ✅ BaseRepository[T] + typed repos, one module per entity group
│   │   ├── exchanges/               # IExchangeAdapter + per-exchange implementations — not yet created
│   │   │   ├── base.py
│   │   │   └── coindcx/
│   │   ├── strategies/              # IStrategy implementations + indicator library — not yet created
│   │   ├── forecasting/             # model inference service, model registry client — not yet created
│   │   ├── ai_advisory/             # Claude integration (advisory only) — not yet created
│   │   ├── decision_pipeline/       # signal aggregator, TradeDecision — not yet created
│   │   ├── risk/                    # risk engine (logic; schema already exists in db/models/risk.py) — not yet created
│   │   ├── execution/               # OMS, simulated + live execution adapters — not yet created
│   │   ├── portfolio/               # positions, PnL, reconciliation (logic; schema exists) — not yet created
│   │   ├── backtesting/             # backtest runner (logic; schema exists as test_runs) — not yet created
│   │   ├── forward_testing/         # forward-test runner — not yet created
│   │   ├── analytics/               # performance metrics (logic; schema exists) — not yet created
│   │   ├── notifications/           # alerting (logic; schema exists) — not yet created
│   │   ├── db/                      # ✅ models/ (18 modules, 35 tables), session.py (engine/pool/transactions/retry)
│   │   └── main.py                  # not yet created — no FastAPI app exists yet
│   ├── alembic/                     # ✅ 3 migrations: initial schema, partitions, RBAC seed
│   └── tests/
│       ├── unit/                    # ✅ schema validation tests
│       ├── integration/             # ✅ migrations, repositories, relationships tests
│       └── fixtures/                # ✅ factories.py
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

- **Resolved during Core Domain & Database build:** SQLAlchemy's default `Enum` column type stores the Python enum member's *name* (`'DEMO'`), not its `.value` (`'demo'`). This silently broke every `server_default=text(f"'{Enum.X.value}'")` and any plain string comparison against a column value — caught by a failed `alembic upgrade head` during the initial migration, not by review. Fixed centrally via `values_callable` in `Base.type_annotation_map` (`backend/app/db/models/base.py`), with a regression test (`test_native_enum_types_use_lowercase_values`). If you add a new native-enum column and it starts rejecting lowercase values, check that its Python enum class is a `str, enum.Enum` subclass whose `.value`s are what you expect to see in the database — this class of bug is exactly what regressed once already.
- **Open (tracked, not a defect):** TimescaleDB is not provisioned in the current environment; `candles`/`order_book_snapshots` use native PostgreSQL partitioning as an interim (ADR-011, `DATABASE.md` §4/§1). No application code depends on this changing, but Phase 3 (continuous aggregates, retention policies) does.
- **Open (tracked, not a defect):** No FastAPI application (`app/main.py`, `app/api/`) exists yet — the database layer has no HTTP surface. This is expected; `ROADMAP.md` Phase 1/2 cover that.

## 10. Current TODO List

See `TASKS.md` for the authoritative, granular list. The Core Domain & Database work (schema, models, migrations, repositories, tests) is complete — see `DATABASE.md`. Immediate next steps, only when explicitly instructed to start implementation: the remaining `ROADMAP.md` Phase 1 items not covered by this work (FastAPI app scaffolding, CI/CD skeleton, JWT auth, `pydantic-settings`-driven app startup beyond DB config), then Phase 2 — Exchange Integration Layer.

## 11. How Future Claude Sessions Should Work

- Start by reading `CLAUDE.md` → `PROJECT_CONTEXT.md` → `TASKS.md`, in that order.
- Treat `ARCHITECTURE.md` and `DECISIONS.md` as binding unless the user explicitly asks to change them — and if you do change them, update the doc in the same commit as the code change.
- Do not write application code during a planning/documentation request. Do not skip documentation during an implementation request.
- Keep changes scoped to what was asked. Do not "improve" unrelated code or restructure folders as a side effect of an unrelated task.
- Every feature: logging + tests + docs, no exceptions, no "I'll add tests later."
- Prefer extending an existing module over creating a new one; prefer a new module over overloading an existing one with unrelated responsibility.
- Never place real API keys, secrets, or credentials in code, commits, or documentation examples — use placeholders (`<YOUR_API_KEY>`) consistently.
- After finishing a unit of work: run tests, verify the build, update docs, commit with a meaningful message — then stop and report, don't chain into unrelated follow-up work without checking in.
