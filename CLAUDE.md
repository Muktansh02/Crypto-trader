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

**Phase: Authentication, User Management & Secure API Credential Vault — substantially complete.**

This corresponds to `ROADMAP.md` Phase 1 (Foundations: repo scaffolding, config, JWT auth, RBAC) plus the credential-vault portion of Phase 2 (encrypted storage/retrieval of exchange API credentials), pulled forward together because they were commissioned as one unit of work. **CoinDCX integration itself (the exchange adapter, HMAC signing, order placement) is explicitly out of scope and not started** — only the secure foundation it will sit on top of.

Backend application code now exists under `backend/` (Python 3.12, FastAPI, SQLAlchemy 2.0 async, Alembic, Argon2id, JWT). No frontend code exists yet (`ROADMAP.md` Phase 14) — this phase is backend-only.

### Completed Phases
- [x] Phase 0: Project planning, architecture design, and full documentation suite.
- [~] Phase 1 (Foundations): repo scaffolding, config/secrets loading, structured logging, base DB schema, JWT auth, RBAC scaffolding — **done**. CI pipeline skeleton — **done** (`.github/workflows/backend-ci.yml`), unverified end-to-end in this session's sandbox (no registry network access for the Docker build step — see `SECURITY.md` §13). Pre-commit hooks — **not yet added**.
- [~] Phase 2 (Exchange Integration Layer): only the "encrypted storage and retrieval of exchange API credentials" deliverable is done. `IExchangeAdapter`, `CoinDCXAdapter`, and everything else in Phase 2 — **not started**.

### Pending Phases
See `ROADMAP.md` for the full phase breakdown with objectives, deliverables, dependencies, acceptance criteria, and effort estimates. At a glance, in order:
1. Foundations — substantially complete, see above
2. Exchange Integration Layer (abstract adapter + CoinDCX) — credential vault done, adapter not started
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

*(Enforced starting this phase for the backend; frontend standards remain locked-in-but-unenforced until Phase 14 creates the frontend.)*

- **Language/runtime:** Python 3.12+ for backend, TypeScript (strict mode) for frontend.
- **Style:** `black` + `isort` + `ruff` for Python; `eslint` + `prettier` for TypeScript. Enforced in CI (`.github/workflows/backend-ci.yml`) for the backend — no unformatted code merges. Pre-commit hooks are not yet configured (tracked in `SECURITY.md` §13 alongside secrets-scanning).
- **Typing:** Full type hints on all Python function signatures; `mypy --strict` runs clean over `backend/app` (see `backend/pyproject.toml` `[tool.mypy]`) and in CI. TypeScript `strict: true` (not yet applicable — no frontend code).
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

Current structure — modules marked `(empty)` are placeholders for later phases, not yet created; everything else exists:

```
crypto-trader/
├── backend/
│   ├── app/
│   │   ├── api/                  # FastAPI routers: deps.py (DI, RBAC) + v1/ (auth, users, settings, credentials, admin, health)
│   │   ├── core/                 # config, security (JWT/Argon2id), encryption (vault), logging, rate_limit, csrf, middleware, exceptions, password_policy
│   │   ├── domain/                # user.py (RBAC enums/permission bundles), credential.py (SupportedExchange, CredentialStatus)
│   │   ├── schemas/                # Pydantic request/response schemas per resource
│   │   ├── services/               # AuthService, UserService, VaultService, SettingsService, AdminService, AuditService, EmailSender port
│   │   ├── repositories/           # Repository pattern: user, role, refresh_token, credential, settings, audit_log
│   │   ├── db/                      # SQLAlchemy models/, base.py, session.py, seed.py (RBAC seed data)
│   │   ├── exchanges/               # (empty — Phase 2) IExchangeAdapter + per-exchange implementations
│   │   │   ├── base.py
│   │   │   └── coindcx/
│   │   ├── strategies/              # (empty — Phase 4)
│   │   ├── forecasting/             # (empty — Phase 8)
│   │   ├── ai_advisory/             # (empty — Phase 9)
│   │   ├── decision_pipeline/       # (empty — Phase 10)
│   │   ├── risk/                    # (empty — Phase 5)
│   │   ├── execution/               # (empty — Phase 6)
│   │   ├── portfolio/               # (empty — Phase 13)
│   │   ├── backtesting/             # (empty — Phase 7)
│   │   ├── forward_testing/         # (empty — Phase 11)
│   │   ├── analytics/               # (empty — Phase 13)
│   │   ├── notifications/           # (empty — Phase 15)
│   │   └── main.py
│   ├── alembic/                     # migrations (env.py, versions/)
│   ├── tests/
│   │   ├── unit/
│   │   ├── integration/
│   │   └── conftest.py
│   ├── pyproject.toml
│   ├── Dockerfile
│   └── .env.example
├── frontend/                        # (empty — Phase 14)
├── .github/workflows/backend-ci.yml
├── docker-compose.yml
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

This phase adds (see `DECISIONS.md` ADR-009 through ADR-013): permission-based RBAC with DB-editable role bundles; server-tracked, rotating refresh tokens with reuse-detection; per-record envelope encryption for the credential vault with versioned master keys; CSRF deliberately unwired (bearer-only API); OAuth schema scaffolded but not implemented.

Decisions still open (to be resolved before the relevant phase starts): background job framework (Celery vs Arq), model registry tooling (MLflow vs simpler artifact versioning) for Forecasting, exact signal-aggregation weighting formula, frontend state-management library, container orchestration target for production, and (new) how `accounts` (Phase 2) reconciles with this phase's `user_id`-scoped `exchange_credentials` (`DATABASE.md` §3).

## 9. Known Issues

- **No bootstrap path for the first admin user** — admin role assignment itself requires an existing admin. See `SECURITY.md` §13 for the tracked resolution options.
- **MFA (TOTP) is not implemented** — schema columns exist, enrollment/verification flows don't. Required before Phase 12 (Live Trading).
- **Docker image build was not verified in this session's sandbox** (no network access to the Docker Hub registry) — `Dockerfile`/`docker-compose.yml` are written but should be smoke-tested in an environment with registry access before relying on them.
- **Secrets-scanning is not wired into CI** — dependency scanning (`pip-audit`) is, but runs advisory (non-blocking) pending a findings-baseline review.
- **`accounts` vs `user_id`-scoped credentials**: `exchange_credentials.user_id` will need reconciling with the `accounts` entity once Phase 2 introduces it — see `DATABASE.md` §3.

## 10. Current TODO List

See `TASKS.md` for the authoritative, granular list. Immediate next step: begin **Phase 2 — Exchange Integration Layer** (CoinDCX adapter), only when explicitly instructed — this phase deliberately stopped short of it. Before that, resolving the known issues above (especially the admin-bootstrap gap) is recommended.

## 11. How Future Claude Sessions Should Work

- Start by reading `CLAUDE.md` → `PROJECT_CONTEXT.md` → `TASKS.md`, in that order.
- Treat `ARCHITECTURE.md` and `DECISIONS.md` as binding unless the user explicitly asks to change them — and if you do change them, update the doc in the same commit as the code change.
- Do not write application code during a planning/documentation request. Do not skip documentation during an implementation request.
- Keep changes scoped to what was asked. Do not "improve" unrelated code or restructure folders as a side effect of an unrelated task.
- Every feature: logging + tests + docs, no exceptions, no "I'll add tests later."
- Prefer extending an existing module over creating a new one; prefer a new module over overloading an existing one with unrelated responsibility.
- Never place real API keys, secrets, or credentials in code, commits, or documentation examples — use placeholders (`<YOUR_API_KEY>`) consistently.
- After finishing a unit of work: run tests, verify the build, update docs, commit with a meaningful message — then stop and report, don't chain into unrelated follow-up work without checking in.
