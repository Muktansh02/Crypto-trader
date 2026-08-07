# DECISIONS.md — Architecture Decision Records (ADR)

Log of significant technical/architectural decisions, in short ADR format. Newest first. Add a new entry rather than editing history — if a decision is reversed, record a new ADR that supersedes the old one and mark the old one accordingly.

Format per entry: **Context → Decision → Consequences → Status**.

---

## ADR-013: OAuth is schema-ready but not implemented this phase

- **Context:** `CLAUDE.md`'s Phase 3 scope (authentication/user management/vault) requires an "OAuth-ready architecture" without requiring a working OAuth login flow, and without knowing which providers will matter yet.
- **Decision:** Add an `oauth_accounts` table (`user_id`, `provider`, `provider_user_id`, unique on `(provider, provider_user_id)`) and make `users.password_hash` nullable so a future OAuth-only account can exist without a local password. No provider integration, callback handling, or token exchange is implemented.
- **Consequences:** A future OAuth phase adds a provider client + callback route + row insert into `oauth_accounts` linked to an existing or newly created `User` — no migration needed on the `users`/`oauth_accounts` tables themselves. Until that phase, the table is unused dead weight; acceptable given the alternative (a later migration touching the identity table) is riskier once real users exist.
- **Status:** Accepted.

## ADR-012: CSRF protection is not wired into the bearer-token API

- **Context:** `SECURITY.md` calls for "CSRF protection where applicable." CSRF is a cross-site-request-forgery risk specifically when a browser automatically attaches ambient credentials (cookies) to a request the site didn't intend; it does not apply to APIs authenticated purely via an `Authorization: Bearer <token>` header, which browsers never attach automatically.
- **Decision:** All `/api/v1/*` endpoints in this phase authenticate via bearer access tokens only — no session cookie is ever set by the API. A double-submit-cookie CSRF helper (`app/core/csrf.py`) is implemented and unit-testable but intentionally not wired into any route, held in reserve for a future cookie-based flow (e.g. a browser-only refresh-token cookie) that would need it.
- **Consequences:** No CSRF middleware overhead or token-echo requirement on the current API surface. If a future phase introduces cookie-based auth for the frontend, `app/core/csrf.py` must be wired in at that point — this is a tracked gap, not an oversight, and is called out in `SECURITY.md`.
- **Status:** Accepted.

## ADR-011: Credential vault uses per-record envelope encryption with a versioned master key

- **Context:** `SECURITY.md` requires exchange API credentials to be encrypted at rest with an environment-based master key, and this phase additionally requires credential versioning/rotation and forward compatibility with a master-key rotation without a full data re-encrypt.
- **Decision:** Each secret field (API key/secret/passphrase) is encrypted with a freshly generated, one-time AES-256-GCM data key (DEK); the DEK itself is encrypted ("wrapped") with a master key (KEK) resolved from `VAULT_MASTER_KEY`/`VAULT_MASTER_KEY_VERSION`, and the whole envelope (wrapped DEK + nonces + ciphertext + KEK version tag) is stored as one base64 blob per field (`app/core/encryption.py`). `MasterKeyRegistry` can hold multiple KEK versions simultaneously, so a rotated master key only requires re-wrapping stored DEKs (`EnvelopeEncryptor.rewrap`), not re-encrypting the underlying secrets.
- **Consequences:** Compromise of one encrypted blob does not expose the master key; master-key rotation is an O(records) re-wrap, not a full re-encrypt; adding an exchange never touches this module (`SupportedExchange` is the only registry point, per `ARCHITECTURE.md` §5). Cost: slightly larger stored ciphertext than raw AES-GCM (JSON envelope + double encryption), judged acceptable for credential-sized secrets.
- **Status:** Accepted.

## ADR-010: Refresh tokens are server-tracked and rotate on every use

- **Context:** `SECURITY.md` requires revocable sessions (logout, logout-everywhere) and brute-force/session-theft resistance, which a purely stateless JWT refresh token cannot provide (a leaked stateless refresh token remains valid until natural expiry with no way to revoke it).
- **Decision:** Refresh tokens are opaque random values, stored server-side only as a SHA-256 hash (`refresh_tokens` table) — never in plaintext — alongside a `family_id`. Every `/auth/refresh` call revokes the presented token and issues a new one in the same family. Presenting an already-revoked token is treated as evidence of token theft and revokes the entire family immediately (all sessions descended from that login). `POST /auth/logout` revokes one token; `POST /auth/logout-everywhere` revokes every active token for the user regardless of family.
- **Consequences:** A stolen-and-reused refresh token is detected and contained automatically; logout/logout-everywhere are real, not just client-side token deletion. Cost: one DB write per token refresh (acceptable; refresh happens far less often than access-token use, which stays fully stateless).
- **Status:** Accepted.

## ADR-009: RBAC is permission-based, not role-name-based, with roles as reusable bundles

- **Context:** `CLAUDE.md`/`ARCHITECTURE.md` §17 specify `admin`/`trader`/`viewer` roles; this phase also requires an admin foundation with future-editable role/permission management, which a hardcoded `if role == "admin"` check everywhere would not support.
- **Decision:** Fine-grained `Permission` codes (`app/domain/user.py`, e.g. `users:read_any`, `credentials:write_self`, `admin:manage_roles`) are the unit of authorization; `Role`s are DB-editable bundles of permissions (`role_permissions`), seeded from `DEFAULT_ROLE_PERMISSIONS` at startup (`app/db/seed.py`) but mutable afterwards. API routes depend on `require_permission(code)` (`app/api/deps.py`), never on a role-name string comparison. The active user's permission set is embedded in the access-token JWT at issuance so authorization checks don't require a DB round-trip per request.
- **Consequences:** Adding a new role or reassigning what `trader` can do is a data change, not a code change. Cost: a role's permission changes only take effect for a user on their next login/refresh (the JWT is the source of truth for the token's lifetime, by design — see ADR-010 on why refresh is cheap) — acceptable given access tokens are short-lived (15 min default).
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
| Background job framework: Celery vs Arq | Phase 1 | Arq is lighter-weight and asyncio-native (fits FastAPI's async style); Celery has a larger ecosystem and more mature scheduling/monitoring tooling. Leaning Arq pending a spike. |
| Model registry approach for Forecasting | Phase 8 | MLflow vs. a simpler home-grown versioned-artifact-in-object-storage approach. Leaning toward starting simple (versioned S3/MinIO paths + metadata table) and introducing MLflow only if model iteration velocity demands it. |
| Exact signal-aggregation weighting formula | Phase 10 | Needs a dedicated design spike with worked examples before implementation; must be config-driven, not hardcoded. |
| Frontend state-management library | Phase 14 | Candidates: React Query (server state) + Zustand (client state) vs. Redux Toolkit. Leaning React Query + Zustand for simplicity given mostly server-driven state. |
| Production container orchestration target | Phase 18 | Kubernetes vs. a managed container platform (e.g., ECS/Fargate, Cloud Run). Depends on team ops expertise and budget at that time; deferred deliberately. |
