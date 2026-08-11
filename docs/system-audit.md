# System Audit — Phase 14: End-to-End Integration & Production Readiness

**Date:** 2026-08-11
**Scope:** Full-repository audit of the AI Algorithmic Crypto Trading Platform as it exists on the consolidated trunk (see `CLAUDE.md`/`PROJECT_CONTEXT.md`, last updated 2026-08-08). This is an audit and integration-test pass, **not** an implementation phase — no missing subsystem (Decision Pipeline, Forward Testing, Research Lab, Readiness Engine) was built to make this audit's scenarios "pass." Their absence is itself the headline finding.
**Method:** direct code inspection (file:line citations throughout), three parallel research passes over (1) backend component wiring, (2) frontend + full API surface, (3) database/migrations/concurrency, plus new integration/security tests exercising the real chain end-to-end, `pytest`/`ruff`/`black`/`mypy`/`eslint`/`tsc`/`vitest`/`next build`, an Alembic migration round-trip, `pip-audit`/`npm audit`, and a repository-wide live-safety/secret scan.

**Post-merge editorial note (`DECISIONS.md` ADR-041, 2026-08-11):** this audit was written against a trunk that, unknown to the session that wrote it, was itself missing five other independently-built branches (Decision Pipeline, Forward Testing/Readiness, Research Lab, and — most relevant here — Production Infrastructure). Merging those in resolved several findings below without any deliberate action by this document's own findings: **§1's Decision Pipeline/Forward Testing/Research Lab/Readiness "Does not exist" rows are now real** (see `CLAUDE.md` §3), and **CRITICAL-2 (unauthenticated risk kill-switch/emergency-stop/circuit-breaker endpoints) is now closed** — the merged-in production-ops branch added admin bearer-token auth to exactly those endpoints (`DECISIONS.md` ADR-039; regression test: `tests/security/test_risk_engine_not_wired_to_demo_execution.py::TestRiskRouterKillSwitchRequiresAuth`). **CRITICAL-1 (the fuller `RiskEngine` disconnected from the only order-placement path) is not fully closed** — `DecisionPipeline`-originated orders now do go through the full `RiskEngine` (a new path this audit's own trunk didn't have), but orders placed directly via the Demo API still only go through `BasicDemoRiskGate`, so the underlying two-gates-not-unified problem this finding describes remains real, just on a narrower slice of the order-placement surface than when this document was written. The rest of this document's findings (CRITICAL-3/4, HIGH-1/3/4/5/6, all MEDIUM/LOW/INFORMATIONAL items) have not been individually re-verified against the merged trunk — treat them as still-open unless a specific ADR says otherwise.

---

## 0. Correction to the task brief

The audit brief (and `CLAUDE.md`'s own instruction to read them) names `docs/decision-pipeline.md`, `docs/forward-testing.md`, `docs/research-lab.md`, and `docs/live-readiness.md`. **None of these files, nor the subsystems they'd document, exist in this repository.** Confirmed by `git log`, `find docs -type f`, and `find backend/app -maxdepth 1 -type d`: there is no `app/decision_pipeline/`, `app/forward_testing/`, `app/research/`, or `app/readiness/` anywhere in the codebase, and `TASKS.md` itself lists Decision Pipeline (Phase 10) through Documentation Finalization (Phase 19) as "not started."

Per `CLAUDE.md` §7/§11 ("never start a phase before its dependencies are done," "only start Phase 10+ when explicitly instructed," "do not blindly fix everything — classify findings"), this audit does **not** build those subsystems. Building a Decision Pipeline, Trade Journal-adjacent Forward Test runner, Research Lab, or Readiness Engine from scratch in order to make this audit's own end-to-end scenario "pass" would itself be an unauthorized, undocumented implementation of Phases 10–14 disguised as an audit — exactly the kind of fabrication the audit brief's own "NO FABRICATION" section warns against. Instead, every section below states plainly what exists, what was tested, and what cannot be tested because it does not exist.

---

## 1. Architecture — verified component inventory

| Component (per the audit's own list) | Exists? | Location | Wired to neighbors? |
|---|---|---|---|
| Market Data | Yes | `app/services/market_data_service.py`, `historical_downloader.py`, `orderbook_manager.py` | Feeds DB (`db/repository.py`); consumed by Forecasting and (via seeded candles) Strategy tests. No live automated Strategy consumer. |
| Feature Engineering | Yes | `app/strategies/features/pipeline.py`, `indicators.py` | Consumed by Strategy Engine directly. |
| Strategies | Yes | `app/strategies/` (5 reference strategies, ensemble, regime, filters) | Produces `Signal`; **no automated caller** — signals are only generated on-demand via `/api/v1/signals/generate` (unauthenticated) or in tests/backtests. |
| Forecasting | Yes | `app/forecasting/` (Chronos-Bolt optional + 4 baselines) | `ForecastAwareStrategy` can wrap a strategy to downgrade to HOLD; **no automated caller** wires this into any order-placement path. |
| LLM Advisory | Yes | `app/ai_advisory/` | `build_evidence` takes a real `Signal`; forecast/portfolio/risk context are **caller-supplied placeholders**, not auto-read (`ai_advisory/evidence_builder.py:69,72,85,122,129`). Advisory-only by construction (`DefaultDecisionPolicy` never lets AI override the deterministic action). |
| Decision Pipeline | **Does not exist** | — | N/A — `ROADMAP.md` Phase 10, "not started." |
| Risk Engine | Yes, but **two disconnected gates** | `app/risk/interface.py::BasicDemoRiskGate` (wired) vs. `app/risk/pipeline.py::RiskEngine` (not wired) | See CRITICAL-1 below — the fuller engine is provably never consulted by the only order-placement path that exists. |
| Demo Execution | Yes | `app/execution/demo_engine.py` | Real, DB-persisted, safety-tested against ever reaching CoinDCX. |
| Portfolio | Partial | `app/portfolio/` (cash ledger + position math only, no service/API/persistence of its own) | Used exclusively by `DemoExecutionEngine`; not a standalone service. |
| Trade Journal | Yes (demo-scoped) | `db/models.py::DemoTrade` / `demo_trades` table, auto-generated on position close | DB-persisted, real. |
| Forward Testing | **Does not exist** | — | `ROADMAP.md` Phase 11, "not started." |
| Research Lab | **Does not exist** | — | Not in `ROADMAP.md` under any phase found in this repo; no code, no docs. |
| Readiness Engine | **Does not exist** | — | Same as above. |
| Monitoring | Minimal | `app/services/market_health.py` (liveness only) | No Prometheus/Grafana (`ROADMAP.md` Phase 16, "not started"). |
| Alerts | **Does not exist** | — | `ROADMAP.md` Phase 15, "not started." No email/webhook notification code anywhere. |
| Authentication | Partial | `app/api/v1/auth.py`, `core/security.py` | Register/login + JWT issuance only. No refresh-token consumption endpoint, no RBAC, no MFA (§6.4 below). |
| Database | Yes | `backend/alembic/versions/000{1,2,3}_*.py`, `db/models.py` | Verified against sqlite only; never run against Postgres+TimescaleDB in this or any prior session (§5). |
| Scheduler | **Does not exist** | — | No Celery/Arq wiring anywhere (open question in `DECISIONS.md`); historical backfill and replay are invoked on-demand via API, not scheduled. |
| Workers | **Does not exist** | — | Same as above — everything runs in-process inside the FastAPI request/response cycle. |
| Frontend | Yes | `frontend/src/app/{dashboard,exchange,demo,forecasting}` | All pages call real backend endpoints; no mock data found. No page exists for Risk, AI Advisory, Forward Test, Research, or Readiness — those subsystems have no UI (some, like Risk/AI, don't even have auth on their API). |
| API | Yes | `app/api/v1/*.py`, `risk_router.py`, `ai_router.py` | Enumerated in full in §6. |
| Deployment | Config-only | `docker-compose*.yml`, `infra/docker/*/Dockerfile` | `docker compose config` validates; a real `docker compose build` was attempted this session (§8) and failed on network egress to the image registry, not on the Dockerfile itself. |

**Additional structural findings from this session's research** (not previously documented anywhere in the repo):

- **`app/events/`** (an `EventBus` + `DomainEvent` hierarchy) is fully implemented and optionally wired into `DemoExecutionEngine`/`BacktestRunner` constructors, but **`app/main.py` never instantiates an `EventBus` or passes one to either** — it is 100% dead at runtime today. No `.subscribe()` call exists anywhere outside tests.
- **`app/repositories/base.py`** (`BaseRepository[ModelT]`) is never subclassed anywhere — dead scaffolding. The two real repository modules (`db/repository.py`, `db/demo_repository.py`) are hand-written and don't use it.
- **Six genuinely dead files** (~235 lines): `app/core/exceptions.py` (its exception handlers are never registered on the FastAPI app), `app/core/middleware.py` (`RequestLoggingMiddleware` is never `add_middleware`'d — the *only* general-purpose request-logging facility in the codebase is unwired), `app/core/redis.py` (no Redis client is constructed anywhere despite Redis being an architectural dependency), `app/repositories/base.py`, `app/ai_advisory/providers/factory.py`, `app/ai_advisory/providers/fallback.py` (a documented provider-fallback feature that the actual router bypasses with inline logic).
- **Two independent position domain models** (`domain/trading.py::Position` used by execution/portfolio vs. `domain/position.py::PositionState` used by risk/strategy) with **no conversion function between them anywhere** — a real demo position cannot be fed into the Risk Engine's position-aware logic without a caller manually re-deriving one, and nothing does this today.
- **Two independent rate limiters** (`services/rate_limiter.py::TokenBucketRateLimiter` for exchange calls, `ai_advisory/rate_limit.py::SlidingWindowRateLimiter` for LLM calls) and **four independently-authored `security_guard.py` boundary modules** (strategies/ai_advisory/risk/forecasting), each hand-copied rather than sharing a base.
- **Three disjoint, mutually-unaware audit/event logs**: `ExecutionEvent` (DB-persisted, real), `RiskEventLog` (in-memory only, resets on restart), `AuditTrail` for AI decisions (in-memory only). A "why was this trade allowed" investigation today requires correlating three separate logs, two of which vanish on process restart.

---

## 2. End-to-end data flow — what was actually verified

The audit brief's flow diagram (`Market Data → Feature Engine → Strategy → Forecast → LLM Advisory → Decision Pipeline → Risk Engine → Demo Execution → Portfolio → Trade Journal → Forward Test → Research Lab → Readiness Engine`) was checked link-by-link, **not assumed from class names**:

| Link | Verified? | Evidence |
|---|---|---|
| Market Data → Feature Engine | Yes | `compute_features`/`validate_market_data` consume `MarketDataWindow` built from real candles (`tests/integration/test_market_data_to_signal.py`, reused here). |
| Feature Engine → Strategy | Yes | `strategy.generate_signal(context, features)` — real. |
| Strategy → Forecast | **Manual only** | `ForecastAwareStrategy` can wrap a strategy, but nothing in production code constructs one; this session's new `tests/integration/test_e2e_system_audit.py` demonstrates the composition works, with an explicit note that the manual `Candle` type translation it performs (`app.strategies.market_types.Candle` → `app.domain.market.Candle`, per `DECISIONS.md` ADR-024) is a seam no production code closes today. |
| Forecast → LLM Advisory | **Documented placeholder only** | `evidence_builder.py`'s `ForecastEvidence` is built from caller-supplied data, not a real `Forecast` object — no code converts one to the other. |
| Strategy/Forecast → LLM Advisory (evidence) | Yes | `build_evidence()` reshapes real `Signal` objects; proven with a real Strategy Engine signal in both the pre-existing `test_ai_advisory_pipeline.py` and this session's new test. |
| LLM Advisory → Decision Pipeline | **Does not exist** | No aggregator reads `DecisionEvidence`+`LLMDecisionContext` together with a Strategy signal and a Risk decision to produce one `TradeDecision`. This session's test performs that aggregation manually inside the test itself, exactly reproducing the "AI never overrides the deterministic action" invariant documented in `ARCHITECTURE.md` §9.4 — but there is no such code in `app/`. |
| Decision Pipeline → Risk Engine | **Does not exist** (no pipeline to call it) | The fuller `RiskEngine.evaluate()` is real and independently callable/tested, but nothing upstream of it in a real request path calls it — see CRITICAL-1. |
| Risk Engine → Demo Execution | **False today** — this is the audit's most important finding | `DemoAccountService._risk_limits()` hardcodes `risk_gate=BasicDemoRiskGate()` (`app/services/demo_account_service.py:184`) on every call. `app.risk.pipeline.RiskEngine` is never imported outside `app/risk/` itself and `api/v1/risk_router.py`. Proven executable in `tests/security/test_risk_engine_not_wired_to_demo_execution.py`: tripping the standalone `RiskEngine`'s kill switch and emergency stop via the real, running `/api/v1/risk` API has **zero effect** on `POST /api/v1/demo/accounts/{id}/orders`, which still returns `201`. |
| Demo Execution → Portfolio | Yes | `VirtualLedger`/`Position` update atomically within the same DB transaction as the order (`app/services/demo_account_service.py:260-311`). |
| Portfolio → Trade Journal | Yes | Closing/reducing a position auto-generates a `DemoTrade` row (`db/demo_repository.py`). |
| Trade Journal → Forward Test | **Does not exist** | No Forward Test runner to consume it. |
| → Research Lab | **Does not exist** | No such module. |
| → Readiness Engine | **Does not exist** | No such module. |

**Conclusion:** of the 12 links in the documented flow, 5 are real and automatically wired, 2 are real but only composable manually (no production wiring), 1 is a documented placeholder, 1 is real-but-provably-disconnected-from-the-only-execution-path (the most severe gap), and 3 don't exist at all.

---

## 3. Findings, classified

### CRITICAL

**CRITICAL-1 — The full Risk Engine does not gate the only order-placement path that exists, and this is now demonstrated executably, not just documented.**
`DemoAccountService._risk_limits()` (`backend/app/services/demo_account_service.py:184-185`) constructs a fresh `BasicDemoRiskGate()` on every call; `app.risk.pipeline.RiskEngine` — which implements position sizing, capital reservation, exposure/drawdown/daily-loss circuit breakers, emergency stop, and the platform-wide kill switch (`RISK_ENGINE.md`) — is reachable only via the separate, disconnected `/api/v1/risk/evaluate` endpoint. New test `backend/tests/security/test_risk_engine_not_wired_to_demo_execution.py` proves this live: enabling the kill switch or emergency stop through the real running `/api/v1/risk` API has no effect on `POST /api/v1/demo/accounts/{id}/orders`, which still returns `201`. This was already a known limitation in `CLAUDE.md`/`RISK_ENGINE.md`/`DECISIONS.md` ADR-019/ADR-030 — this audit's contribution is turning it into an executable, CI-enforced proof so it cannot regress silently or be quietly "fixed" by loosening the test instead of the architecture.

**CRITICAL-2 — The safety controls that *do* exist for the fuller Risk Engine are themselves unauthenticated.**
Every mutating endpoint under `/api/v1/risk/*` — including `POST /kill-switch`, `POST /emergency-stop`, `POST /circuit-breakers/{type}/reset`, `POST /drawdown/reset` — has zero `Depends(...)` of any kind (`backend/app/api/v1/risk_router.py`, confirmed by grep: no `Depends(` occurrences in the file). Anyone who can reach the API, not just an authorized operator, can flip the platform-wide kill switch, and (per CRITICAL-1) doing so currently accomplishes nothing anyway. `/api/v1/ai/*` and `/api/v1/strategies`/`/signals/generate`/`/regimes/detect`/`/backtests/run` (`strategy_routes.py`) are likewise fully unauthenticated by explicit design (documented in their own module docstrings), a materially different trust boundary from every other router in the app.

**CRITICAL-3 — Demo-order capital accounting is not safe under concurrent Postgres workers, contradicting the code's own comments.**
`VirtualLedger.lock_cash`/`lock_asset` (`app/portfolio/ledger.py`) do no locking at all; the surrounding comment in `app/execution/demo_engine.py:11-17` claims the DB transaction "additionally takes an implicit row lock ... via the ORM's default read-committed + subsequent-write behavior" — this is **not true on Postgres**. A repo-wide grep for `with_for_update`/`FOR UPDATE` found zero uses; `demo_repository.load_ledger`/`get_or_create_position` issue plain `SELECT`s. Under Postgres `READ COMMITTED`, two concurrent orders against the same account can both read the same balance, both debit in memory, and the second `commit()` silently overwrites the first (last-writer-wins double-spend). This only "serializes naturally" on SQLite (whole-database write lock per transaction) — the documented production target is Postgres (`DATABASE.md:9`). Separately, `RiskEngine.CapitalLedger.try_reserve` (`app/risk/state.py`) *is* thread-safe but only within a single process (`threading.Lock`), so it is equally unsafe across multiple worker processes/replicas, and loses all reservations on restart (no persistence).

**CRITICAL-4 — No production migration has ever been run against the documented production database (Postgres+TimescaleDB).**
This session verified a full `alembic upgrade head → downgrade -1 → upgrade head → downgrade base → upgrade head` round-trip against SQLite successfully (see §5). Postgres is unavailable in this sandbox (no daemon), matching every prior session. The `create_hypertable`/`add_retention_policy` statements in migration `0001` (guarded to silently no-op outside Postgres+TimescaleDB, `0001_phase4_initial_schema.py:28-33,201-235`) have **never executed** in this codebase's history. This is a pre-existing, repeatedly-documented gap (`DATABASE.md`, `TASKS.md` "carried over" section) — flagged CRITICAL here because it blocks any real confidence in the storage layer's production behavior, not because it's new.

### HIGH

**HIGH-1 — No rate limiting on any inbound API endpoint**, including `/auth/login` (no brute-force protection) and every mutating trading/risk endpoint. `services/rate_limiter.py` exists but is exclusively used for *outbound* CoinDCX call throttling (confirmed by call-site grep).

**HIGH-2 — No RBAC, no MFA, no refresh-token consumption endpoint.** `User` has no `role` column (`db/models.py:63-72`); JWTs carry a hardcoded, never-checked `roles=["trader"]` claim (`auth.py:71`); refresh tokens are minted but there is no `/auth/refresh` route to redeem them (dead functionality on both ends). Every authenticated endpoint treats any valid JWT holder identically.

**HIGH-3 — No audit logging on the highest-trust-impact endpoints.** `RequestLoggingMiddleware` (`core/middleware.py`) is fully implemented but never registered on the app (dead code, confirmed by grep — `main.py` only adds `CORSMiddleware`). Auth, exchange-credential connect/disconnect, demo-account reset, and order placement have no dedicated audit trail beyond ordinary application logs.

**HIGH-4 — Order placement has no idempotency protection.** `demo_orders.client_order_id` is `NOT NULL` but has no unique constraint or index, and the API doesn't even accept a client-supplied value — a client retry after a real accept will place a second, distinct order.

**HIGH-5 — Dependency vulnerabilities in auth/crypto-critical packages.** `pip-audit` (run this session) flags known CVEs in `cryptography==44.0.0` (used for the credential vault's envelope encryption and Fernet keys) and `pyjwt==2.10.1` (used for all session auth), plus `aiohttp`, `starlette`, `python-multipart`, `python-socketio`. None were exploited or further investigated in this session (out of scope), but the auth/crypto ones warrant priority triage given what they protect. `npm audit` similarly reports 11 frontend advisories (1 critical — `vitest`, dev-only; 6 high — mostly `next`, some `postcss`/`vite`/`glob`), consistent with the already-documented `DECISIONS.md` ADR-014 Next.js pin.

**HIGH-6 — `app/events/`'s EventBus is entirely dead at runtime.** ARCHITECTURE.md §20 describes an event-driven evolution path; the mechanism is built and unit-tested but `main.py` never instantiates it, so no order/fill/position event is ever published in the running application today.

### MEDIUM

- **MEDIUM-1**: Two independent, non-interoperable position models (`domain/trading.py::Position` vs `domain/position.py::PositionState`) with no conversion function — blocks any future wiring of a real position into the Risk Engine without new glue code.
- **MEDIUM-2**: Two independent backtest runners (`app/strategies/backtest.py` vs `app/backtesting/`) and two independent `Candle`/`Timeframe` type systems (`app.strategies.market_types` vs `app.domain.market`) — both pre-existing, documented (`DECISIONS.md` ADR-024), re-confirmed still unresolved this session, and directly responsible for the manual type-translation this audit's own new integration test had to perform.
- **MEDIUM-3**: Three disjoint audit/event logs (DB-persisted execution events vs. in-memory-only risk events vs. in-memory-only AI decisions) with no cross-referencing — undermines the "one trading event can be traced end-to-end" requirement (§4 below).
- **MEDIUM-4**: `AccountConnectRequest`/register/login flows have no password-complexity policy beyond `min_length=10` and no account lockout.
- **MEDIUM-5**: `users`→cascading deletes (`accounts`, `demo_accounts`, and everything beneath them, including trade/fill/order history) are unconditionally `ON DELETE CASCADE` — a user delete (no endpoint exists for this today, but the schema permits it) would irrecoverably destroy the audit trail with no soft-delete/archival step.
- **MEDIUM-6**: `demo_orders` has no `updated_at` column (inconsistent with every other timestamped table) — cosmetic/audit-completeness gap, not a correctness bug (repository always sets fields explicitly).
- **MEDIUM-7**: Docker images are config-validated (`docker compose config` succeeds) but a real `docker compose build` attempted this session failed on the base-image registry pull being blocked by this sandbox's network egress policy — a different failure mode than prior sessions' "no daemon," but still no actual build verification has ever completed for this repo (§8).

### LOW

- **LOW-1**: `GET /api/v1/health/ready` and `ExchangeConnectionStatus.is_healthy` both treat an `UNKNOWN` websocket/REST connectivity state as equivalent to healthy — narrow, non-trading-critical, but a genuinely-never-connected exchange could still report `"status": "ok"`.
- **LOW-2**: `market_replay_sessions.demo_account_id` is nullable in the schema even though `replay_service.py`'s own docstring states a session is "always bound to an existing Demo Account" — the code defends against the null case, but the schema is looser than the stated invariant.
- **LOW-3**: `frontend/package.json`'s `description` field is stale ("Phase 4: CoinDCX connection page & read-only dashboard widgets") relative to the actual Phase 5/8 feature set now shipped (demo trading, backtesting, forecasting).
- **LOW-4**: Four independently-authored `security_guard.py` modules (strategies/ai_advisory/risk/forecasting) share no common base — cosmetic duplication, not a functional gap (each is independently correct and tested).

### INFORMATIONAL

- No misleading profitability claims were found anywhere in the frontend (grep for "guaranteed"/"risk-free"/"best strategy"/etc. across `frontend/` returned zero promotional hits — every trading-related string found is a disclaimer, e.g. "Demo Trading is fully simulated — no real CoinDCX order is ever placed," "Predictions are not guarantees.").
- No secrets, API keys, or credentials were found committed anywhere in tracked files or git history (targeted pattern scan across all commits + current tree).
- Every FK across all 3 migrations specifies `ondelete="CASCADE"` explicitly — no silent-orphan-row risk exists (a different, and arguably worse for audit-trail purposes, risk exists instead — see MEDIUM-5).
- All market-data ingestion paths (`candles`, `market_trades`, `ticker_snapshots`, `ingestion_status`) have real, DB-enforced dedup keys and are genuinely idempotent.

---

## 4. Correlation / trace ID audit

No unified correlation ID exists across the chain today. What exists: `DemoOrder.client_order_id` (server-generated UUID, `app/domain/trading.py`), `RiskDecision`/risk audit entries (own, in-memory-only IDs), AI Advisory `decision_id`/`evidence_id` (own, in-memory-only IDs), `ExecutionEvent` rows (DB-persisted, keyed by `account_id`/`backtest_id`, not a shared trace ID). None of these IDs reference each other. A "why did/didn't this trade happen" investigation today requires manually correlating four independently-ID'd systems by timestamp and market, with two of the four (risk, AI advisory) vanishing on process restart. **No minimal trace-ID system was implemented in this session** — per `CLAUDE.md`'s "don't blindly fix everything" and "keep changes scoped," retrofitting a correlation ID across five independent domains that don't share a Decision Pipeline to begin with is Decision Pipeline (Phase 10) scope, not an audit-session patch. This is recorded here as a finding for that future phase to address, not silently worked around.

## 5. Migration test results

Ran on this session's sandbox (SQLite, since no Postgres instance is available — same limitation as every prior session, explicitly not worked around):

```
alembic upgrade head        → OK
alembic downgrade -1        → OK
alembic upgrade head        → OK
alembic downgrade base      → OK
alembic upgrade head        → OK
```

Full round-trip (fresh DB → head → down one → up → down to base → up again) passes cleanly. **Postgres/TimescaleDB validation remains untested** — no daemon available in this sandbox; do not treat the SQLite result as proof the `create_hypertable`/retention-policy statements work (see CRITICAL-4).

## 6. API audit summary

Full endpoint-by-endpoint table was produced during research (auth/method/purpose for all ~55 routes across 11 routers); condensed here:

- **Authenticated by default**: `/exchange/*`, `/account/*`, `/market/*`, `/demo/*`, `/backtests/*`, `/replay/*`, `/forecasting/*` — all correctly require `Depends(get_current_user)`.
- **Unauthenticated by explicit design** (documented in their own module docstrings): `/auth/register`, `/auth/login`, `/health`, `/health/ready` — correct.
- **Unauthenticated, but should probably not be** given what they control: `/api/v1/risk/*` (including kill-switch/emergency-stop — CRITICAL-2), `/api/v1/ai/*`, `/api/v1/strategies`, `/signals/generate`, `/regimes/detect`, `/backtests/run` (the in-memory Strategy Engine endpoints).
- **Validation**: every mutating endpoint uses Pydantic request models with field constraints (`gt=0`, `min_length`, etc.) — confirmed present everywhere, no gaps found.
- **Rate limiting**: none on any inbound endpoint (HIGH-1).
- **Audit logging**: present only for risk-engine and AI-advisory mutations (both in-memory-only); absent for auth, exchange-credential, and demo-order endpoints (HIGH-3).
- **WebSocket endpoints**: none exist. The frontend's "WebSocket Status" widget reflects exchange-side connectivity reported over REST polling, not a browser WebSocket connection — `ARCHITECTURE.md §16`'s "single authenticated WebSocket channel" is unbuilt.

## 7. Live-safety audit — call-path traced, not just grepped

Confirmed by tracing actual call graphs (not string search alone):

- `ExchangeProvider`/`ExchangeReadOnlyClient` (`app/exchanges/base.py`) expose **no** `place_order`/`submit_order`/`cancel_order` method at all — proven both by direct reading and by `tests/security/test_no_live_execution.py::TestNoOrderPlacementSurfaceOnExchangeInterface`.
- `LiveExecutionEngine` (`app/execution/live_engine.py`) holds no reference to any exchange client, imports nothing exchange-related, and raises unconditionally from construction and every method — verified both statically (AST import scan) and behaviorally (existing test suite).
- `Settings.live_trading_enabled` is hard-clamped `False` in `app/core/config.py:39-45` independent of the raw `LIVE_TRADING_ENABLED` env field, and `app/risk/pipeline.py:71-72` independently asserts `LIVE_TRADING_ENABLED` must be `False` at `RiskEngine` construction time — **two separate, independent hard clamps**, not one.
- A full demo order lifecycle (create/market/limit/cancel/stop-loss/evaluate/close) was proven, via HTTP-client monkeypatching, to make **zero** CoinDCX HTTP calls (`tests/security/test_no_live_execution.py::TestFullDemoFlowNeverTouchesCoinDCXHttp`, pre-existing and re-verified passing this session).
- **New this session**: `tests/security/test_no_withdrawal_capability.py` structurally proves (AST scan of every function/method name in `app/`, plus a live route-table scan of the running app) that no withdrawal/transfer/wallet-send capability exists anywhere — not just that a grep for the word "withdraw" came up empty.
- **New this session**: `tests/security/test_risk_engine_not_wired_to_demo_execution.py` proves the risk-bypass gap executably (CRITICAL-1).

**Result: BLOCKED**, as required — no live-execution path was reachable by any method attempted (API, direct component construction, or protocol inspection).

## 8. Docker / build results

- `docker compose config` — **valid** (both `docker-compose.yml` and merged with `docker-compose.prod.yml`).
- `docker compose build` — **attempted this session** (a Docker daemon is present in this sandbox, unlike prior sessions). The daemon started successfully, but the build failed immediately at the base-image pull step (`failed to resolve source metadata for docker.io/docker/dockerfile:1: ... Forbidden`) — this sandbox's network egress policy blocks the Docker Hub registry CDN. This is a sandbox network-policy limitation, not a Dockerfile defect; no build has ever completed in this repository's history across any session. Do not treat `docker compose config`'s success as build verification.

## 9. Test suite results

| Metric | Value |
|---|---|
| Backend tests before this session's changes | 857 passed, 1 skipped |
| Backend tests after this session's changes | **871 passed, 1 skipped** |
| New tests added | 14 (11 in `tests/integration/test_e2e_system_audit.py` + `tests/security/test_risk_engine_not_wired_to_demo_execution.py`, 3 in `tests/security/test_no_withdrawal_capability.py`) |
| Backend `ruff check` | Clean |
| Backend `black --check` | Clean |
| Backend `mypy app` | Clean (0 errors, 171 files) |
| Frontend `vitest run` | 16 passed (unchanged from prior session — no frontend code was touched) |
| Frontend `next lint` | Clean |
| Frontend `tsc --noEmit` | Clean |
| Frontend `next build` | Succeeds, all 9 routes build |
| `pip-audit` | Multiple known CVEs found in `cryptography`, `pyjwt`, `aiohttp`, `starlette`, `python-multipart`, `python-socketio` — see HIGH-5 |
| `npm audit` | 11 advisories (1 critical/dev-only, 6 high mostly `next`) — see HIGH-5, consistent with pre-existing `DECISIONS.md` ADR-014 |
| Secret scan (tracked files + full git history) | Clean — no hits |
| Alembic migration round-trip (SQLite) | Passes fully; Postgres untested (no daemon) — CRITICAL-4 |
| `docker compose config` | Valid |
| `docker compose build` | Blocked by sandbox network policy (registry pull forbidden) — not a code defect |

New test files (all passing, all reviewed for what they do and do not prove — see each file's own docstring for the precise claim):
- `backend/tests/integration/test_e2e_system_audit.py` — full chain composition (market data → features → strategy → forecast → AI advisory → risk engine), no-trade/kill-switch scenario, exposure-cap-reject scenario, stale-data/insufficient-data/forecast-unavailable/LLM-malformed/LLM-unavailable fail-closed scenarios.
- `backend/tests/security/test_risk_engine_not_wired_to_demo_execution.py` — CRITICAL-1, executable proof.
- `backend/tests/security/test_no_withdrawal_capability.py` — structural proof of no withdrawal capability.

## 10. Production readiness scorecard

Per the audit brief's explicit instruction, this is **not** a single blended score — each category is independent, and a high score in one does not offset a low score in another.

| Category | Assessment | Basis |
|---|---|---|
| Architecture | Sound design, large integration gap | `ARCHITECTURE.md` is coherent and the layering is respected everywhere checked; but 3 of 12 documented pipeline stages don't exist and a 4th (Risk gating Execution) is disconnected. |
| Correctness | Good within tested units, unproven end-to-end | 871/871 non-skipped tests pass; every component is individually well-tested (indicator lookahead, no-lookahead backtesting, risk math, forecast leakage). No test — before this session — exercised the full chain together; this session added that, exposing CRITICAL-1 in the process. |
| Security | Multiple critical gaps | Live-trading/withdrawal boundaries are excellent (multiply-redundant, executably proven). Auth/authz around trading-relevant control surfaces (risk kill switch, AI advisory) is not (CRITICAL-2, HIGH-1, HIGH-2). |
| Risk | Logic is strong; enforcement is not connected | The standalone `RiskEngine`'s rule coverage is comprehensive and well-tested in isolation. It provides zero actual protection today because nothing calls it on the order path (CRITICAL-1). |
| Reliability | Unproven under concurrency/production DB | Single-process/SQLite behavior is solid; concurrent-Postgres safety is not (CRITICAL-3); Postgres itself has never been exercised (CRITICAL-4). |
| Observability | Minimal | Structured logging exists; the one general request-logging middleware is dead code; no metrics/dashboards/alerting exist at all. |
| Data quality | Good | Real dedup/idempotency on all market-data ingestion; look-ahead protection is enforced and tested in both Strategy and Forecasting layers. |
| Model quality | Honestly represented | Baselines are real and mandatory comparison points; Chronos-Bolt remains unverified against real weights (network-blocked, honestly documented, not fabricated). |
| Forward testing | Non-existent | No runner, no promotion policy, no code. |
| Research | Non-existent | No module, no docs. |
| Readiness | Non-existent | No module, no docs — this document is the closest thing to a readiness assessment that exists, and it is manual/one-time, not an engine. |
| Deployment | Config-only | Compose/CI config is coherent; no build has ever completed in this repo's history (sandbox limitation, not a defect found in the config itself). |
| Documentation | Generally accurate, now more so | `CLAUDE.md`/`PROJECT_CONTEXT.md`/`ARCHITECTURE.md`/`RISK_ENGINE.md` already documented most of these gaps candidly before this audit — a rare positive finding. A few staleness nits were found (LOW-3) and are noted, not silently fixed, since correcting `package.json` metadata was out of this audit's stated scope and not requested.

## 11. GO/NO-GO

**`SYSTEM_NOT_READY_FOR_LIVE_REVIEW`**

This determines only whether the engineering platform is far enough along to *begin* a future live-canary discussion — it is not, and does not grant, permission to enable live trading, which remains architecturally impossible today (§7) regardless of this determination.

### Exact blockers before a live-canary implementation could even be discussed

1. Unify `RiskEngine` and `BasicDemoRiskGate` into one mandatory gate in front of the order-placement path (CRITICAL-1) — the single most important item, already correctly identified as the top priority in `PROJECT_CONTEXT.md`/`TASKS.md` before this audit.
2. Authenticate and authorize the risk kill-switch/emergency-stop/circuit-breaker endpoints (CRITICAL-2).
3. Fix demo-order capital accounting for concurrent-Postgres safety, or explicitly document and enforce single-process/single-writer deployment until it's fixed (CRITICAL-3).
4. Run and pass the full migration suite against real Postgres+TimescaleDB at least once (CRITICAL-4).
5. Build the Decision Pipeline (Phase 10) — without it, "Risk Engine gates every decision" is a specification, not a running system, no matter how good the Risk Engine's own logic is.
6. Add RBAC/MFA/rate limiting (HIGH-1, HIGH-2) before any endpoint here could reasonably face real users or real capital.
7. Triage the `cryptography`/`pyjwt` CVEs flagged by `pip-audit` given their role in session auth and credential encryption (HIGH-5).

None of these require architectural redesign — `RISK_ENGINE.md`'s own framing is correct: "the core logic does not need to be rewritten, only integrated." That integration has not happened yet.

## 12. Known limitations of this audit itself

- Postgres+TimescaleDB, a real Docker build, and a real Chronos-Bolt weight download were all unavailable in this sandbox (network egress policy / no long-lived daemon in prior comparable sessions) — every claim above about them is scoped to "SQLite-verified" or "config-validated," never overstated as more.
- This audit did not attempt a full penetration test (SQL injection/path traversal/API abuse fuzzing) — FastAPI's/SQLAlchemy's defaults (parameterized queries, Pydantic validation) were spot-checked, not exhaustively fuzzed. Flagged as a gap, not silently skipped: `ROADMAP.md` Phase 17 (Security Hardening & Audit) remains the right place for that deeper pass.
- Cost-per-decision/trade/hour estimates were not fabricated in this document because no real LLM/infrastructure spend has ever been incurred in this sandbox (the default provider is `MockLLMProvider`, zero cost by construction) — `app/ai_advisory/cost.py`'s existing, already-labeled-as-estimate token/cost model is the right source for this, not a number invented for this report.
