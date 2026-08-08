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

**Phase: 0 — Planning & Architecture (complete). Phase 1–3, 5, 6, 7, 8 — not started. Two standalone modules exist (Strategy & Signal Intelligence Engine, AI Advisory / LLM Market Intelligence Engine — see below) but neither satisfies its nominally-corresponding `ROADMAP.md` phase in full.**

### Completed Phases
- [x] Phase 0: Project planning, architecture design, and full documentation suite.
- [~] Strategy & Signal Intelligence Engine: a self-contained module (`backend/app/{domain,strategies,api}`) implementing indicators, feature pipeline, regime detection, 5 reference strategies, signal ensemble/filters, a scope-limited backtest runner, and an in-process API — no DB, no exchange, no auth. Built under a task label of "Phase 6" that does **not** match this repo's own `ROADMAP.md` numbering; functionally it is closest to `ROADMAP.md` Phase 4 plus narrow slices of Phases 7/10/13. **Read `docs/strategy-engine.md` §0 before assuming this satisfies any specific `ROADMAP.md` phase — it does not, on its own, satisfy Phases 1–3, 5, 7, 10, 12, or 13.** 122 tests passing; `ruff`/`black`/`mypy --strict` clean.
- [~] AI Advisory / LLM Market Intelligence Engine: a self-contained module (`backend/app/ai_advisory`, `backend/app/api/v1/ai_router.py`) implementing a structured evidence packet, versioned prompts, an OpenRouter provider abstraction with a mock offline default, strict-schema response validation with numeric sanity checks, decision caching/rate-limiting/budget guards, an event-driven trigger system, evidence-agreement/decision-quality scoring, a strategy+forecast+LLM combination policy, an append-only decision audit trail, post-trade analysis, and an in-process API — no DB, no exchange, no auth, no real market-data/forecast/risk/portfolio feed. Built under a task label of "Phase 8" that does **not** match this repo's own `ROADMAP.md` numbering; functionally it is closest to `ROADMAP.md` Phase 9 (AI Advisory Layer), expanded well beyond that phase's original scope. **Read `docs/llm-architecture.md` §0 before assuming this satisfies any specific `ROADMAP.md` phase — it does not, on its own, satisfy Phases 1–3, 5, 6, 7, 8, or 10.** 141 new tests passing (unit/security/prompt-injection/integration); `ruff`/`black`/`mypy --strict` clean.

### Pending Phases
`ROADMAP.md` Phases 1–3, 5, 6, 7 (full Backtesting Engine), 8 (Forecasting Models), 9 (full AI Advisory integration), 10–19 are all still fully pending — none of their acceptance criteria (real exchange integration, persisted DB-backed strategy config, Risk Engine gate, live/forward-test data, frontend) are met by the two standalone modules above. See `ROADMAP.md` for the full phase breakdown with objectives, deliverables, dependencies, acceptance criteria, and effort estimates. At a glance, in order:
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

Target structure for Phase 1 onward. **Partially created:** `backend/{pyproject.toml, app/{domain,strategies,api},tests}` exist today as the Strategy & Signal Intelligence Engine (see `docs/strategy-engine.md`); every other directory below is still not created.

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

- The Strategy & Signal Intelligence Engine has no persistence, no auth, and no live/exchange data feed by design — see `docs/strategy-engine.md` §15 "Known Limitations" for the full list (no Risk Engine, no walk-forward/optimization tooling, non-vectorized indicators, single-timeframe strategies only, no frontend).
- The AI Advisory / LLM Market Intelligence Engine has no persistence, no auth, no real Forecasting/Risk/Portfolio Service to source evidence from, and no historical-simulation/backtest wiring by design — see `docs/llm-architecture.md` §16 "Known Limitations" for the full list.
- No other real defects tracked yet since most of the platform still has no code.

## 10. Current TODO List

See `TASKS.md` for the authoritative, granular list. Immediate next step: begin **Phase 1 — Foundations** (repo scaffolding, CI/CD skeleton, config/secrets management, base DB schema, auth), only when explicitly instructed to start implementation — the Strategy Engine module does not remove this dependency.

## 11. How Future Claude Sessions Should Work

- Start by reading `CLAUDE.md` → `PROJECT_CONTEXT.md` → `TASKS.md`, in that order.
- Treat `ARCHITECTURE.md` and `DECISIONS.md` as binding unless the user explicitly asks to change them — and if you do change them, update the doc in the same commit as the code change.
- Do not write application code during a planning/documentation request. Do not skip documentation during an implementation request.
- Keep changes scoped to what was asked. Do not "improve" unrelated code or restructure folders as a side effect of an unrelated task.
- Every feature: logging + tests + docs, no exceptions, no "I'll add tests later."
- Prefer extending an existing module over creating a new one; prefer a new module over overloading an existing one with unrelated responsibility.
- Never place real API keys, secrets, or credentials in code, commits, or documentation examples — use placeholders (`<YOUR_API_KEY>`) consistently.
- After finishing a unit of work: run tests, verify the build, update docs, commit with a meaningful message — then stop and report, don't chain into unrelated follow-up work without checking in.
