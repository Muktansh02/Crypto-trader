# DECISIONS.md — Architecture Decision Records (ADR)

Log of significant technical/architectural decisions, in short ADR format. Newest first. Add a new entry rather than editing history — if a decision is reversed, record a new ADR that supersedes the old one and mark the old one accordingly.

Format per entry: **Context → Decision → Consequences → Status**.

---

## ADR-014: Phase 1 ("Foundations") delivered in two stages — Scaffold, then Auth & Base Schema

- **Context:** `ROADMAP.md`'s original Phase 1 bundled repo scaffolding, `docker-compose`, CI, config/logging *and* JWT auth + `users`/`accounts`/`roles` tables into one phase. The instruction that kicked off this session's work was explicitly scoped to infrastructure only ("No business logic... No tables yet" for the database, "Do NOT create pages yet" for the frontend) — a narrower slice than the full original Phase 1.
- **Decision:** Split Phase 1 into two stages rather than renumber the 19-phase roadmap (nothing beyond Phase 0 had shipped, but Phase 2+ dependency references throughout the docs point to "Phase 1" as a unit, and renumbering all of them was judged higher-risk than adding a sub-stage marker):
  - **Stage A — Project Scaffold** (this session): repo layout, FastAPI/Next.js app skeletons, DB connection plumbing + Alembic wiring with zero tables, Docker (dev+prod), structured logging, global error handling, pytest/Vitest + coverage, CI. No auth, no ORM models, no pages.
  - **Stage B — Authentication & Base Schema** (not started): JWT issuance/refresh, password hashing, RBAC scaffolding, and the `users`/`accounts`/`roles` Alembic migrations. Phase 1's original acceptance criteria ("...enforces JWT auth on a protected sample route") is only met once Stage B lands.
  - `ROADMAP.md` and `TASKS.md` mark Stage A complete and Stage B as the immediate next work, still under the "Phase 1" heading.
- **Consequences:** Phase 2 (Exchange Integration) still correctly depends on all of Phase 1, i.e. both stages — Stage B is not optional, just sequenced after this scaffold. Future sessions must not treat "Phase 1: COMPLETE" as license to skip Stage B.
- **Status:** Accepted.

## ADR-013: CI workflows live in `.github/workflows/`, not `infra/ci/`

- **Context:** `CLAUDE.md` §6's original folder sketch put CI config under `infra/ci/`. GitHub Actions only discovers workflow files under `.github/workflows/` at the repo root — there is no way to relocate that path.
- **Decision:** GitHub Actions workflow YAML lives in `.github/workflows/` (`ci.yml` added in Phase 1). `infra/` is reserved for Docker (`infra/docker/`) and, from Phase 18, Kubernetes manifests (`infra/k8s/`); no `infra/ci/` directory is created.
- **Consequences:** `CLAUDE.md` §6 is corrected to match. Any future CI-adjacent tooling that *isn't* a GitHub-discovered file (e.g. shared shell helpers a workflow calls into) can still live under `infra/ci/` if it ever appears — the workflow files themselves cannot.
- **Status:** Accepted.

## ADR-012: Backend build system and packaging — Hatchling via `pyproject.toml`

- **Context:** `backend/pyproject.toml` needs a PEP 517 build backend to support `pip install -e .`. `uv` (ADR-011) is dependency/environment tooling, not a build backend by itself.
- **Decision:** Use `hatchling` as the build backend (`[build-system]` in `pyproject.toml`), with the `app` package built from `backend/app/`.
- **Consequences:** Minimal-config, standards-compliant (PEP 621) packaging with no custom `setup.py`. Revisit only if the backend needs to ship as a distributable wheel with more complex packaging needs (not expected pre-Phase 18).
- **Status:** Accepted.

## ADR-011: Backend dependency management — `uv`

- **Context:** `DEPLOYMENT.md` §3 left the backend package-manager choice open (`pip`/`uv`/`poetry`) pending Phase 1.
- **Decision:** Use [`uv`](https://docs.astral.sh/uv/) for virtualenv creation and dependency installation, driven by a standard PEP 621 `pyproject.toml` (no `poetry`-specific metadata format). CI installs via `astral-sh/setup-uv`; the backend Dockerfile uses the official `ghcr.io/astral-sh/uv` image to copy the `uv` binary into the build.
- **Consequences:** Fast, reproducible installs in both CI and Docker; no separate lockfile-format lock-in (`uv` reads standard `pyproject.toml`/`requirements` inputs). Developers need `uv` installed locally (documented in `backend/README.md` and `scripts/bootstrap.sh`) instead of bare `pip`.
- **Status:** Accepted.

## ADR-010: Standard API response envelope

- **Context:** `API_REFERENCE.md` §1 specified an error envelope (`{"error": {...}}`) but not a success envelope, leaving endpoint response shape inconsistent across implementers.
- **Decision:** Every `api/v1` endpoint returns `APIResponse` (`{"success": true, "data": ..., "meta": ...}`) on success and `APIError` (`{"success": false, "error": {"code", "message", "details"}}`) on failure, implemented once in `backend/app/core/responses.py` and wired to global FastAPI exception handlers (`backend/app/core/exceptions.py`) so every unhandled error, validation failure, and HTTP exception is normalized automatically.
- **Consequences:** API consumers can branch on `success` alone instead of per-endpoint shape guessing. `API_REFERENCE.md` §1 is updated to document both envelopes.
- **Status:** Accepted.

## ADR-009: Docker images use multi-stage `development`/`production` build targets

- **Context:** `DEPLOYMENT.md` §2 requires a `docker-compose` dev stack with hot-reload; production needs a minimal, non-root runtime image with no dev tooling or bind-mounted source.
- **Decision:** Both `infra/docker/backend/Dockerfile` and `infra/docker/frontend/Dockerfile` are single multi-stage files with named `development` and `production` targets (plus internal `deps`/`build`/`builder` caching stages), selected via `docker-compose.yml`'s `build.target`. `docker-compose.prod.yml` is a Compose overlay (`docker compose -f docker-compose.yml -f docker-compose.prod.yml`) that switches the target to `production`, drops source bind-mounts using the Compose `!reset` tag, and removes host port publishing for `postgres`/`redis`. The frontend production image uses Next.js `output: "standalone"`.
- **Consequences:** One Dockerfile per service to maintain instead of two; both stages share cached dependency-install layers. Compose's default list-merge behavior *appends* rather than replaces, so any future overlay field that must fully replace a base list (not just add to it) needs the explicit `!reset` tag — documented here since it is easy to silently get wrong (a bind-mount or published port can leak into "production" otherwise).
- **Status:** Accepted.

## ADR-008: Frontend framework — React + Next.js + TypeScript

- **Context:** Need a dashboard covering trading blotters, portfolio views, strategy config, backtest UI, and real-time updates. Team familiarity and ecosystem maturity for charting/real-time UI matter.
- **Decision:** React with Next.js (TypeScript, strict mode), TailwindCSS for styling.
- **Consequences:** Strong ecosystem for charting (TradingView lightweight-charts, Recharts) and WebSocket integration. Next.js gives routing/SSR flexibility if a marketing/docs surface is added later. Requires a Node.js build toolchain in CI/deploy.
- **Status:** Accepted.

## ADR-007: Backend framework — Python + FastAPI

- **Context:** Need async-friendly REST + WebSocket APIs, strong typing, and a good fit with the Python-heavy data/ML ecosystem (pandas, PyTorch, scikit-learn) used by Forecasting and Backtesting.
- **Decision:** Python 3.12+, FastAPI, Pydantic v2 for schemas/validation, SQLAlchemy 2.0 (async) + Alembic for persistence.
- **Consequences:** Single language across API, data pipeline, ML inference, and background jobs simplifies tooling and hiring. FastAPI's native async support fits WebSocket-heavy real-time requirements. Type-checking (`mypy`) becomes important given Python's dynamic typing.
- **Status:** Accepted.

## ADR-006: Storage — PostgreSQL + TimescaleDB, Redis

- **Context:** Need reliable relational storage (users, strategies, orders, trades) and efficient time-series storage (ticks, OHLCV) plus caching/pub-sub/queueing.
- **Decision:** PostgreSQL 16 as the primary relational store, with the TimescaleDB extension for hypertables on market-data tables. Redis 7 for caching, pub/sub, and background-job queueing.
- **Consequences:** One relational engine to operate (Timescale is a Postgres extension, not a separate DB to manage), avoiding a bespoke time-series DB dependency while still getting hypertable performance. Redis adds an operational dependency but is standard and low-overhead.
- **Status:** Accepted.

## ADR-005: Exchange abstraction pattern

- **Context:** Platform must support CoinDCX initially but allow future exchanges without touching core trading logic.
- **Decision:** Define `IExchangeAdapter` as a Python Protocol/ABC with a fixed method contract (balances, ticker, orderbook, OHLCV, order placement/cancel/status, market-data and account-update subscriptions) operating exclusively on shared, exchange-neutral domain models. Concrete adapters live under `exchanges/<name>/` and are resolved via a factory/registry keyed by exchange name from configuration.
- **Consequences:** Adding an exchange is additive (new adapter + registration), never a change to strategy/risk/execution/decision code. Requires discipline to keep exchange-specific quirks (rate limits, payload shapes, error codes) fully contained inside the adapter.
- **Status:** Accepted.

## ADR-004: Decision Pipeline never lets a single source trigger a trade

- **Context:** The project's core requirement: trading decisions must never rely on a single LLM (or any single) signal source.
- **Decision:** All trade intent is formed by a Signal Aggregator combining Strategy Engine signals, Forecasting Engine output, and an optional AI Advisory (Claude) opinion into a single scored `TradeDecision`, which then passes through a mandatory, non-bypassable Risk Engine gate before reaching the Execution Engine. The Risk Engine can only veto/downsize, never upgrade, a decision.
- **Consequences:** No code path may call `place_order` except the Execution Engine, and the Execution Engine only accepts Risk-Engine-approved decisions. This is enforced architecturally (module boundaries), not just by convention, and should be enforced by review/lint checks once implementation begins.
- **Status:** Accepted.

## ADR-003: Claude is advisory-only, optional, and asynchronous

- **Context:** LLM calls introduce latency, cost, and non-determinism. The project explicitly forbids LLM-only trading decisions.
- **Decision:** The AI Advisory Layer produces a structured `AdvisoryOpinion` (stance, confidence, rationale) from a fixed, well-defined prompt template — not open-ended chat. It is invoked asynchronously, cached, rate-limited, and is one weighted input to the Signal Aggregator (ADR-004). It is fully disableable per strategy (`advisory_enabled: false`), and the platform must be able to trade with it off.
- **Consequences:** A Claude outage/latency spike/cost spike never blocks or degrades core trading. Requires a defined advisory timeout and a documented default weight low enough that a single bad advisory opinion cannot dominate the aggregated decision.
- **Status:** Accepted.

## ADR-002: Backtesting, Forward Testing, and Live Trading share one pipeline

- **Context:** Divergence between backtest logic and live logic is a classic source of strategies that "work" in backtest but fail live (or vice versa).
- **Decision:** Backtesting, Forward Testing, and Live Trading all run through the identical Strategy Engine, Forecasting Engine, Decision Pipeline, and Risk Engine code. Only the Execution component differs: `SimulatedExecutionAdapter` (Backtest/Forward-Test) vs. `LiveExecutionAdapter` (Live), both implementing the same execution interface.
- **Consequences:** Guarantees like-for-like comparability of performance metrics across modes and eliminates an entire class of "backtest-only bugs." Requires the simulated adapter to model fills/slippage/fees realistically enough to be trustworthy — this is itself a design/validation responsibility, not an afterthought.
- **Status:** Accepted.

## ADR-001: Documentation-first project governance

- **Context:** This is a long-term, production-grade project explicitly requiring clean architecture over speed, with a mandate that every feature ship with logging, tests, and documentation, and that future Claude sessions be able to resume work correctly.
- **Decision:** Establish the full documentation suite (`CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `TASKS.md`, `CHANGELOG.md`, `README.md`, `DECISIONS.md`, `ROADMAP.md`, `SECURITY.md`, `RISK_ENGINE.md`, `API_REFERENCE.md`, `DATABASE.md`, `DEPLOYMENT.md`, `TESTING.md`, `CONTRIBUTING.md`) before any application code, and require every future change to update the relevant docs in the same commit as the code.
- **Consequences:** Slower start, but any future session (or engineer) can resume work correctly without re-deriving context, and architectural drift is caught early because docs are treated as binding, not aspirational.
- **Status:** Accepted.

---

## Open Questions (not yet decided — resolve before the phase that needs them)

| Question | Needed by | Notes |
|---|---|---|
| Background job framework: Celery vs Arq | Phase 1 Stage B / Phase 3 | Arq is lighter-weight and asyncio-native (fits FastAPI's async style); Celery has a larger ecosystem and more mature scheduling/monitoring tooling. Leaning Arq pending a spike. Not needed by Phase 1 Stage A (this scaffold ships no background jobs) or Stage B (auth has none either) — first real need is Phase 3 market-data ingestion. |
| Model registry approach for Forecasting | Phase 8 | MLflow vs. a simpler home-grown versioned-artifact-in-object-storage approach. Leaning toward starting simple (versioned S3/MinIO paths + metadata table) and introducing MLflow only if model iteration velocity demands it. |
| Exact signal-aggregation weighting formula | Phase 10 | Needs a dedicated design spike with worked examples before implementation; must be config-driven, not hardcoded. |
| Frontend state-management library | Phase 14 | Candidates: React Query (server state) + Zustand (client state) vs. Redux Toolkit. Leaning React Query + Zustand for simplicity given mostly server-driven state. |
| Production container orchestration target | Phase 18 | Kubernetes vs. a managed container platform (e.g., ECS/Fargate, Cloud Run). Depends on team ops expertise and budget at that time; deferred deliberately. |
