# PROJECT_CONTEXT.md — Current Snapshot

This file is a living status snapshot. Update it at the end of every work session so the next session (Claude or human) can resume without re-deriving context. For narrative history of decisions, see `DECISIONS.md`; for the phase plan, see `ROADMAP.md`; for granular tasks, see `TASKS.md`.

**Last updated:** 2026-08-11
**Updated by:** Branch-consolidation session (Claude) — discovered and merged six previously-unmerged, independently-built branches onto this trunk in one pass: `phase-10-demo-trading-bsja1q` (Decision Pipeline + Autonomous Demo Trading Orchestrator), `phase-11-forward-testing-b1r7oj` (Forward Testing + a new Readiness Engine), `phase-11-research-lab-7kon2q` (Research Lab), `research-lab-strategy-validation-09na1b` (the branch that had already reconciled the previous two and added the `StrategyCandidate` workflow), and `phase-12-production-deployment-dk5szx` (production ops/reliability infrastructure, DEMO ONLY). See `DECISIONS.md` ADR-041 for the full discovery-and-merge record, and ADR-032 through ADR-040 for the individual decisions carried over from each source branch. The narrative sections below are preserved largely as each source branch wrote them (dates reflect when each was originally built, not this merge), with the "Next Milestone" / "Database Status" / "API Status" / "Deployment Status" / "Testing Status" / "Current Blockers" / "How to Resume" sections rewritten to describe the merged trunk as a whole.

---

## Current Architecture

Full detail in `ARCHITECTURE.md`. Summary: Python/FastAPI backend, React/Next.js/TypeScript frontend, PostgreSQL + TimescaleDB, Redis. Exchange-agnostic core via `ExchangeProvider`/`ExchangeReadOnlyClient` (read-only, no order-placement capability anywhere), CoinDCX as the first implementation, `MockExchangeProvider` for tests.

## Production Infrastructure & Reliability (external task label "Phase 12", DEMO ONLY)

Before writing code, the session that built this discovered the incoming task spec assumed
things that didn't exist in the repo at the time: an autonomous 24/7 demo trading bot,
and "Phases 0–11" complete. Neither was true at that point — `ROADMAP.md` Phase 10
(Decision Pipeline) and Phase 11 (Forward Testing) were unstarted on any branch that
session could see, and there was no unattended trade-origination loop anywhere in the
codebase it started from. Rather than fabricate a bot to supervise, it built the production
infrastructure and reliability layer for the system that *actually existed* at the time
(the FastAPI app, Demo Trading, Risk Engine, AI Advisory, Forecasting), with the
watchdog/heartbeat mechanism generic and proven against a real long-running task (the
heartbeat loop itself) so it would be ready to supervise a future bot loop. That bot loop
(`TradingOrchestrator`) now exists on this trunk, merged in by this session — see the
Decision Pipeline section below and `DECISIONS.md` ADR-039/ADR-041 for the full reasoning
and the branch-merge record.

Added, all under `backend/app/`:
- **Config** (`core/config.py`): `ENVIRONMENT` restricted to
  `development`/`test`/`demo`/`production-demo` (no real-money value
  exists); `DEMO_ONLY`/`MAINTENANCE_MODE`/`BOT_AUTOSTART` flags
  (`BOT_AUTOSTART` is wired but inert — no bot loop reads it yet, even
  though `TradingOrchestrator` now exists on this trunk);
  `validate_startup_or_raise()` fails the process fast outside dev/test if
  secrets are placeholders, CORS is wildcard, or the DB is sqlite.
- **`app/ops/`** (new package): `state.py` (`SystemStateService` —
  NORMAL/DEGRADED/HALTED/MAINTENANCE, the fail-closed gate demo order
  placement now consults), `heartbeat.py` (DB-persisted heartbeat with
  retention pruning), `watchdog.py` (generic supervised-restart-with-
  backoff, escalates to HALTED + alert after exhausting its restart
  budget — still supervises only the heartbeat loop, not
  `TradingOrchestrator`'s/`ForwardTestRunner`'s background tasks),
  `alerts.py` (dashboard-logged + DB-persisted alerts, optional
  Telegram/Discord webhook, off by default).
- **Fail-closed gates**: `DemoAccountService.place_order` now refuses new
  orders (503) when the operational state isn't NORMAL, or when
  `MarketHealthTracker` reports the traded symbol's data STALE/INVALID.
- **Admin auth**: the Risk Engine's mutating endpoints
  (`/api/v1/risk/{config/profile,emergency-stop,kill-switch,circuit-breakers/*/reset,drawdown/reset}`)
  now require a valid bearer token — previously anyone could flip the kill
  switch. `emergency-stop`/`kill-switch` specifically use a DB-independent
  auth check (`require_authenticated_token`) so they stay reachable during
  a database outage. `/api/v1/ai/*`, `/api/v1/research/*`,
  `/api/v1/forward-testing/*`, and `/api/v1/orchestrator/*` remain
  unauthenticated (documented gap — see `CLAUDE.md` §9).
- **Rate limiting + security headers** (`core/rate_limit.py`,
  `core/security_headers.py`): per-IP/per-path-prefix sliding-window
  limits; CSP/X-Frame-Options/X-Content-Type-Options/HSTS(non-dev).
- **DB**: `make_engine` now takes pool size/overflow/timeout/recycle from
  config for real (non-sqlite) backends, and a sqlite-specific connect
  timeout for the test/dev backend (merged with the Forward Testing
  branch's own sqlite lock-contention fix, `DECISIONS.md` ADR-036);
  `wait_for_db` retries with backoff before startup proceeds.
- **Health**: `/health` (liveness), `/health/ready` (dependency checks +
  `ready_for_trading`), `/health/detailed` (heartbeat, watchdog, market
  streams, recent alerts), `/health/version` (app/git/schema/risk-config
  versions).
- **Backups**: `scripts/{backup_db,restore_db}.sh` — portable
  `pg_dump`/`pg_restore` wrappers, **run end-to-end on the source branch
  against a real local PostgreSQL 16 instance** (backup → simulated data
  loss → restore → integrity check — see `docs/production-demo-deployment.md`
  §7). Alembic migrations `0001`–`0004` (that branch's own numbering at
  the time — now renumbered `0007`, see `DECISIONS.md` ADR-041) were also
  run against that same real Postgres instance (upgrade/downgrade/upgrade),
  the first time in this repo's history — every prior session's docs said
  this was blocked by "no Postgres available," which was true of their own
  sandboxes but not that one. **Not re-run against this merged trunk's now
  seven-migration chain.**
- **Docker/CI**: `docker-compose.prod.yml` now sets `read_only: true` +
  `tmpfs` for both containers; found and fixed a real pre-existing bug
  (`docker-compose.yml`'s dev `CREDENTIAL_VAULT_MASTER_KEY` placeholder was
  not a syntactically valid Fernet key — the API container would have
  crashed on boot); CI gained a `security-scan` job (`pip-audit`, `npm
  audit`, `gitleaks`).
- **41 new tests** (898 total on that branch, up from 857): `app/ops/`
  unit tests (state/heartbeat/watchdog/alerts), config-validation tests,
  and integration tests proving the fail-closed gates, admin-auth
  enforcement, security headers, and rate limiting actually work
  end-to-end through the API, not just at the unit level.

New docs: `docs/production-demo-deployment.md` (deployment architecture,
free-tier hosting analysis — no provider is both genuinely free and
genuinely 24/7 except a self-hosted Oracle Cloud Always-Free VM),
`docs/disaster-recovery.md`, `docs/operations-runbook.md`.

**Not done / not verified** (see `docs/production-demo-deployment.md` §9
for the full list): no actual cloud deployment (no provider credentials in
that sandbox); no Docker daemon available there to `docker build` (CI's own
`docker-build` job does build for real, on GitHub-hosted runners);
TimescaleDB extension itself unavailable (plain PostgreSQL 16 was);
`pip-audit`/`npm audit` both surfaced real outstanding advisories, neither
mass-upgraded (documented, not fixed — `ROADMAP.md` Phase 17 scope); no
admin HTTP endpoint to toggle maintenance mode or reset a HALTED state
without a restart; `app/ops/` state is in-memory/single-process throughout,
same scope as the existing Risk Engine/AI Advisory engines.

## Research Lab & Strategy Validation (external task label "Phase 12")

**Repo state found at session start** (verified directly): two prior sessions had each branched independently from the Decision Pipeline trunk — `claude/phase-11-forward-testing-b1r7oj` (Forward Testing + a new Readiness Engine) and `claude/phase-11-research-lab-7kon2q` (the Research Lab, external label "Phase 11" — a same-numbered but unrelated task brief) — and neither was ever merged into the other. This session's task explicitly required a Research Lab that reuses the Decision Pipeline, Forward Testing, and Readiness Engine, and that provides evidence back to the Readiness Engine — impossible with the two branches still separate. See `DECISIONS.md` ADR-038 for the full reconciliation record.

**Built this session:**

1. **Merged the two branches onto one trunk.** Both shared a common ancestor and were purely additive relative to each other outside of a handful of integration points (`main.py` lifespan, `api/v1/router.py`, `db/models.py`, `frontend/src/lib/api.ts`, `frontend/src/app/layout.tsx`, a safety-endpoint allowlist test, and every root `.md` doc). Renamed the two genuine collisions rather than silently overwriting either side: the research-lab branch's Alembic migration `0004` → `0005` (chained after forward-testing's own `0004`), and its `DECISIONS.md` `ADR-032` → `ADR-037` (`ADR-032` was already taken on the forward-testing branch by an unrelated decision).
2. **`StrategyCandidate` human-approval workflow** (`app/research/candidates.py`, `app/db/models.py`, migration `0006`) — the task's explicit "Research → Candidate → Human Review → Explicit Approval → Versioned demo configuration" path, which existed on neither source branch. A strict state machine (`RESEARCH → CANDIDATE → REVIEW_REQUIRED → REJECTED | APPROVED_FOR_DEMO → DEPRECATED`); `APPROVED_FOR_DEMO` is reachable through exactly one function (`approve_candidate`), which requires the candidate to be `REVIEW_REQUIRED`, a non-empty justification, and records the caller's authenticated identity. API at `/api/v1/research/candidates*`; a "Strategy Candidates" panel on the `/research` dashboard.
3. **Readiness Integration** (task spec §"Readiness Integration") — a new 12th Readiness Engine gate, `research_validation` (`app/readiness/gates.py`), reading (never writing) completed Research Lab experiments for a forward-test session's strategy: `INSUFFICIENT_EVIDENCE` with no backing experiment, `FAIL` on any `CRITICAL` research warning, else `PASS`.
4. **Forward Test Integration** (task spec §"Forward Test Integration") — `app/research/drift.py::pull_real_forward_metrics` now reads real, completed `ForwardTestSession` evidence for a strategy when it exists, and `compare_backtest_to_forward` prefers it over the walk-forward-window proxy that was the only option before this session.
5. **Cost Analysis / LLM ablation** (task spec §"Cost Analysis"/"LLM Ablation") — `PipelineComponents.llm_cost_accumulator` threads each bar's `LLMDecisionContext.estimated_cost_usd` through to `VariantResult.llm_cost_usd` and `ComponentContribution.llm_cost_usd_delta`, feeding a new `LOW_INCREMENTAL_VALUE` warning when an LLM-including variant's return improvement is small relative to its cost.
6. **Overfitting Detection, properly separated from Robustness** (task spec §"Overfitting Detection" vs §"Robustness") — a new train/validation/test generalization check (`app/research/overfitting.py`, opt-in via `ExperimentConfig.overfitting_check.enabled`) feeds a real `OVERFITTING` warning (train & validation excellent, test poor). The pre-existing sensitivity-driven "isolated profitable parameter value" finding — which previously *also* emitted `OVERFITTING`, conflating two different concepts — now emits `FRAGILE_PARAMETER_REGION` instead, matching the task spec's own separate "Robustness" section.
7. **Regression** (task spec §"Regression") — `warnings_engine.py::check_regression`, run automatically inside `approve_candidate` against the strategy's previously approved candidate; surfaced to the reviewer, never blocking.
8. **Multiple Testing Statistics** (task spec §"Multiple Testing Warning") — `GET /api/v1/research/stats`, shown on the dashboard, surfacing running totals (experiments/strategies/markets/configurations tested) beyond the existing per-run warning.
9. **37 new backend tests** (unit: `test_overfitting.py`, `test_readiness_research_gate.py`, `test_critical_generalization.py`, new classes in `test_warnings_engine.py`; integration: `test_research_candidates.py`, `test_research_forward_test_integration.py`, a new ablation-cost test, an overfitting-wiring smoke test; security: candidate-workflow import-boundary scan, a static no-automatic-promotion AST proof, unauthenticated-candidate-endpoint 401 checks) — **1008 backend tests pass** (up from 971 immediately post-merge), 1 skipped (optional Chronos-Bolt dependency), plus one documented pre-existing flaky test under full-suite load (`test_starting_twice_raises`, sqlite lock contention — `DECISIONS.md` ADR-036, unrelated to this session's changes). `ruff`/`black`/`mypy` all clean. Frontend `next build`/`next lint`/`tsc --noEmit` all pass, including the new candidate UI.
10. **Live-safety scan** (task spec §"Live Safety"): no occurrence of `LIVE_TRADING_ENABLED`/`withdraw`/`transfer`/`wallet-send`/`live order` anywhere in the new code beyond documentation comments reaffirming the boundary.

**Deliberately not built** (see `docs/research-lab.md` §26): an automated Live-eligibility promotion-policy workflow on top of `APPROVED_FOR_DEMO` (that status still only changes what a human sees — nothing consumes it automatically), object storage, PDF export, per-trade regime tracking, an async job queue, infrastructure-cost tracking beyond LLM spend, and merging the still-separate production-infra branch (`claude/phase-12-production-deployment-dk5szx`) — out of scope for this task.

## A Prior Session's Contribution: Forward Testing / Paper Trading (`ROADMAP.md` Phase 11)

**Repo state found at session start** (verified directly, not assumed): the repository's phase branches remained fragmented past the Decision Pipeline session. `origin/claude/phase-10-demo-trading-bsja1q` has the real, tested Decision Pipeline/Orchestrator (`docs/autonomous-demo.md`) this phase depends on; two sibling branches carrying external "Phase 11"/"Phase 12" labels (a Research Lab/ablation package, and production-infra work) were never merged with it and don't correspond to this repo's own `ROADMAP.md` numbering for those phases. No `ReadinessEngine` and no `docs/decision-pipeline.md` exist on *any* branch, despite the task brief assuming both already existed. See `DECISIONS.md` ADR-034 for the full record.

**Built, on top of `phase-10-demo-trading-bsja1q` directly:**

- **`backend/app/forward_testing/`** — `ForwardTestRunner`: a real-time, DEMO-ONLY paper-trading loop reusing the Decision Pipeline/Risk Engine/Demo Execution stack *unmodified*, fed real-(polled)-time market data via the existing `MarketPoller`. DB-persisted, restart-recoverable `ForwardTestSession` (config snapshot written once at first start, never mutated — "experiment immutability"; `app/forward_testing/recovery.py` reattaches every RUNNING/PAUSED session's background loops on process startup — the one durability gap `TradingOrchestrator`'s in-process-only bot registry had). Full decision journal (every outcome — traded or not — with full evidence and timing), freshness-gated (`STALE_MARKET_DATA`), rolling metrics (24h/7d/30d/all, sample-size-aware, market/strategy/regime-scoped), reconciliation (decision→order→fill→position→wallet cross-check, CRITICAL auto-halts new trades), drift detection (win-rate/loss-streak/drawdown, DEGRADED/HALTED auto-halts), forward-vs-backtest divergence flagging (`BACKTEST_FORWARD_DIVERGENCE`, configurable threshold), JSON/CSV/HTML report export.
- **`backend/app/readiness/`** — a new, minimal Readiness Engine. `ForwardTestEvidenceProvider` reads only already-persisted evidence (never infers/recomputes). 11 gates (`forward_test`/`sample_size`/`risk_violations`/`operational_reliability`/`recovery`/`execution_reliability`/`model_health`/`drift`/`performance_stability`/`regime_coverage`/`cost`), each `PASS`/`WATCH`/`FAIL`/`INSUFFICIENT_EVIDENCE` with full provenance — never a fabricated `PASS`.
- **`backend/app/api/v1/forward_testing_routes.py`** — mounted at `/api/v1/forward-testing`: session CRUD/start/pause/resume/stop, decisions/metrics/reconciliation/alerts/readiness/report.
- **`frontend/src/app/forward-testing/`** — list+create page and a 6-tab session detail page, following the existing `demo/[id]/page.tsx` pattern. **Verified against a real running session in a real browser this session** (backend + frontend launched, a session created/started/observed evaluating real Decision Pipeline calls, screenshotted, then stopped and torn down cleanly).
- **Safety**: a fourth independent DEMO-ONLY layer (`ForwardTestSessionConfig.mode: Literal["demo"]` — structurally cannot express a live configuration) on top of the three `docs/autonomous-demo.md` §5 already has. `tests/security/test_forward_testing_demo_only.py`: structural import/text scanning + a full session lifecycle with the shared HTTP transport monkeypatched to raise if ever called.
- **35 new tests** (`tests/integration/test_forward_testing.py`, `tests/security/test_forward_testing_demo_only.py`) — see Testing Status below. **All 917 backend tests pass.**
- **Real bugs found and fixed via testing**: a Python-logging `extra={"message": ...}` key collision (`KeyError` on every alert), a naive-vs-aware datetime comparison crash in two places (sqlite doesn't persist tzinfo despite `DateTime(timezone=True)`), and a real sqlite (test/dev only) lock-contention/orphaned-connection issue under this module's real concurrent background loops (fixed: busy-timeout, deferred first-pass on two loops, and proper `await`-ing of test-side task cancellation — see `DECISIONS.md` ADR-036 for what else was tried and reverted).
- **Deliberately not built**: automated Live-eligibility promotion-policy workflow, external alert delivery, per-session persisted LLM cost, PDF export, distributed session control. Full list: `docs/forward-testing.md` §16.

## An Earlier Session's Contribution: Decision Pipeline / Autonomous Demo Trading Orchestrator

After the branch consolidation below (this session's first contribution), the trunk had four independently-testable layers — Strategy Engine, Forecasting, Risk Engine, AI Advisory — reachable via their own APIs but not wired together. This session built:

- **`backend/app/decision_pipeline/`** — `DecisionPipeline.evaluate()`: one full pass of Strategy Signal → optional Forecast → optional event-triggered AI Advisory → `DefaultDecisionPolicy` (reused as the Signal Aggregator, `DECISIONS.md` ADR-032) → real `RiskEngine.evaluate()` (the mandatory, non-bypassable gate, called upstream of `DemoAccountService.place_order` rather than injected into `DemoExecutionEngine` — see ADR-033) → demo order + deterministic stop-loss/take-profit bracket orders. Every outcome (HOLD, policy downgrade, risk rejection, execution failure, or execution) is persisted as one `ExecutionEvent` audit record — full reconstructability per `ROADMAP.md` Phase 10's own acceptance criteria.
- **`backend/app/orchestrator/`** — `TradingOrchestrator`: continuous, DEMO-ONLY. `MarketPoller` polls `ExchangeReadOnlyClient.get_candles` (no WebSocket candle stream exists yet), deduplicates via a per-(market,timeframe) high-water-mark on candle close time, and never treats an in-progress candle as finalized. On each new closed candle, runs `DecisionPipeline.evaluate()` per configured strategy (respecting cooldown/daily-trade-cap). A separate interval loop re-checks open positions via the pre-existing `DemoAccountService.evaluate_open_orders` (deterministic, never LLM-gated). A reconciliation loop halts new trades on internal-consistency mismatch. Explicit `BotState` machine (STOPPED/STARTING/RUNNING/PAUSED/DEGRADED/HALTED/ERROR/SHUTTING_DOWN) with a checked transition graph. `emergency_stop()` activates the *real* `RiskEngine.state.emergency_stop` controller, shared with every other consumer of that engine instance.
- **`backend/app/api/v1/orchestrator_routes.py`** — mounted at `/api/v1/orchestrator`: create/list/get a bot, start/pause/resume/stop/emergency-stop/reset-emergency-stop, list recent decisions.
- **Safety**: `assert_demo_only()` is a third independent layer on top of `Settings.live_trading_enabled`'s hard clamp and `RiskEngine`'s own `LIVE_TRADING_ENABLED` check — called as the literal first statement of `TradingOrchestrator.start()`, verified by a structural AST test, not just a docstring claim. `tests/security/test_orchestrator_demo_only.py` also runs a full bot lifecycle with the shared HTTP transport monkeypatched to raise if ever called.
- **31 new tests** (unit: candle dedup, state machine, config validation; integration: Decision Pipeline end-to-end including a real BUY with bracket orders, orchestrator lifecycle; security: the safety proofs above). **All backend tests pass** — see Testing Status below.
- **Deliberately not built**: no frontend dashboard, no WebSocket/SSE push, no external alerting, no multi-bot supervisor beyond a per-process registry, the two risk gates (`BasicDemoRiskGate`/`RiskEngine`) are still not unified, no experiment-immutability tracking. Full list: `docs/autonomous-demo.md` §16. The external task spec for this session was a much larger "Autonomous Demo Trading Orchestrator" (dashboard, multi-bot, alerting integrations, etc.); this implements `ROADMAP.md` Phase 10's own narrower, real acceptance criteria plus the safety-critical orchestration loop, not every item in that larger spec.

## What An Earlier Session Found and Did (branch consolidation)

This session started by re-reading `CLAUDE.md` and inspecting the actual repository state, and discovered it did not match this file's own prior narrative: **every phase since Phase 0 had been built on its own independent branch**, forked from the same Phase 0 (docs-only) commit, never merged into another — `phase-1-project-scaffold`, `core-domain-database` (Phase 2), `phase-3-auth-vault`, `phase-4-coindcx-integration`, `phase-5-demo-trading-engine` (built on top of phase-4), `phase-6-strategy-signals`, `phase-8-llm-market-intelligence`, and `phase-9-risk-engine`. Full record in `DECISIONS.md` ADR-020/ADR-030/ADR-031.

**This session's own contribution:** merged the two remaining independently-built branches — `phase-9-risk-engine` and `phase-8-llm-market-intelligence` — onto the trunk that a prior session had already consolidated through Phase 8/"Phase 7" Forecasting. Both branches had forked from the trunk right after Phase 6 (Strategy Engine) landed on `main` — before Phases 1/4/5/7 were themselves consolidated — so neither ever saw that later infrastructure. See `DECISIONS.md` ADR-030/ADR-031 for the merge records.

- **Risk, Position Sizing & Capital Management Engine** (`backend/app/{domain/risk.py,risk,api/v1/risk_router.py}`), now merged onto the trunk — a standalone, DB/exchange-independent module built directly on the Strategy Engine's `Signal`/`PositionState` models, implementing: a versioned `RiskConfiguration` bounded by hard platform ceilings that no profile (including AGGRESSIVE) can exceed, a modular position-sizing engine (fixed-capital/%, risk-per-trade, ATR-based, volatility-/confidence-/liquidity-adjusted — always picks the safest candidate), a thread-safe atomic capital reservation ledger, the full non-bypassable risk pipeline (data quality gate, spot-only short protection, exposure/single-asset/correlated-group caps, position-count limits, liquidity/spread/slippage/volatility checks, all 9 circuit breaker types, loss-streak/strategy-health gating, regime- and evidence-based risk multipliers, stop-loss/take-profit/risk-reward validation, order-frequency/cooldown/duplicate-signal protection), timezone-aware daily/weekly loss limits, an account-level drawdown circuit breaker with manual-reset recovery, a server-side kill switch and emergency stop, an in-memory bounded audit event log, and an unauthenticated in-process FastAPI layer mounted at `/api/v1/risk`.
  - **Important:** this module was built under a task-supplied label of "Phase 9," which does **not** match this repo's own `ROADMAP.md` numbering (see `docs/risk-engine.md` §0 and `DECISIONS.md` ADR-030). It functionally corresponds to `ROADMAP.md` Phase 5. It is **not yet unified** with the pre-existing `BasicDemoRiskGate` that actually gates `DemoExecutionEngine`'s order path — `RiskDecision`s from this fuller engine are still not consumed by the Execution Engine. That unification is Decision Pipeline (repo Phase 10) scope.
- **AI Advisory / LLM Market Intelligence Engine** (`backend/app/ai_advisory`, `backend/app/api/v1/ai_router.py`), now merged onto the trunk — a standalone, DB/exchange-independent module implementing: a standardized `DecisionEvidence` packet (reusing real Strategy Engine `Signal`/`MarketRegime` output, with documented placeholders for the Forecast/Portfolio/Risk layers that now exist on the trunk but aren't yet auto-read into evidence construction), an `LLMProvider` abstraction (`OpenRouterProvider` + offline `MockLLMProvider`), versioned prompts with prompt-injection defense, strict-schema `LLMDecisionContext` output with numeric-sanity validation and hallucination defense (`UNKNOWN` over invention), a decision cache/rate-limiter/budget guard, an event-driven trigger system (4 analysis modes, no per-tick calls), evidence-agreement/decision-quality scoring, a configurable Strategy+Forecast+LLM combination policy that never lets an LLM-only opinion trigger a trade (ADR-004), an append-only decision audit trail, post-trade analysis, and an unauthenticated in-process API mounted at `/api/v1/ai`.
  - **Important:** this module was built under a task-supplied label of "Phase 8," which does **not** match this repo's own `ROADMAP.md` numbering (see `docs/llm-architecture.md` §0 and `DECISIONS.md` ADR-031). It functionally corresponds to `ROADMAP.md` Phase 9 (AI Advisory Layer), expanded well beyond that phase's original scope. It is **not yet wired** to the trunk's real Strategy/Forecasting/Risk output — a caller must hand-supply `DecisionEvidence`. That wiring is Decision Pipeline (repo Phase 10) scope.
- 124 Risk Engine tests + 141 AI Advisory tests, merged alongside the trunk's existing 600 (Strategy Engine, exchange/execution/backtesting/forecasting, etc.) — see Testing Status below for the combined total after merge.

With explicit user direction from a prior session to consolidate the (then six) independent branches before starting the forecasting work, and this session's direction to finish that consolidation "so this problem never comes again":

1. **Established a trunk**: `phase-5-demo-trading-engine` (already includes `phase-4-coindcx-integration`) — exchange adapter, market data, execution engine, demo trading, backtesting/replay, DB layer. 337/339 tests passing at this point (2 pre-existing failures, see below).
2. **Merged `phase-1-project-scaffold`** additively: CI/CD (`.github/workflows/ci.yml`), pre-commit hooks, Docker (`infra/docker/{backend,frontend}/Dockerfile`), `docker-compose.yml`/`docker-compose.prod.yml`. Kept the trunk's already-working app code (`main.py`, `config.py`, `db/base.py`, frontend page/layout/package.json) over phase-1's earlier, superseded scaffolding wherever both defined the same file; rewrote CI/compose env vars and script names to match the trunk's actual settings. See `DECISIONS.md` ADR-021/ADR-022.
3. **Merged `phase-6-strategy-signals`**: the real Strategy & Signal Intelligence Engine (5 reference strategies, indicator library, feature pipeline, regime detection, ensemble, filters, its own backtest runner). Kept its `Candle`/`Timeframe` types self-contained at `app/strategies/market_types.py` rather than unifying with `app/domain/market.py` — see `DECISIONS.md` ADR-024 before assuming the two are interchangeable.
4. **Surveyed but did not deep-merge `phase-3-auth-vault` and `core-domain-database`**: both redesigned the entire foundational layer (config/db/auth) independently; neither's content (RBAC, refresh-token rotation, portfolio/risk/notification/audit tables) is required by any session's work so far on this trunk, and force-reconciling two independent schema designs against the trunk's own working, tested `User`/`Account`/`ExchangeCredential` schema and envelope-encryption credential vault risked regressing already-tested code for no functional benefit — the trunk's own foundation is not a stub, it's a separate, proven implementation of the same scope. See `DECISIONS.md` ADR-023. Both branches remain available on `origin/claude/*` as historical reference only.
5. **Stabilized the merged backend**: fixed the only mypy error (an orphaned dead file), fixed all lint issues (including one real bug — a stray `%%` in an f-string), and **found and fixed a genuine pre-existing bug** in `MarketDataService`'s sampling throttle that this file previously mis-attributed to "resource contention flakiness" — it was actually a deterministic bug triggered whenever container uptime is below the configured sample interval (`time.monotonic()`'s reference point is undefined, not epoch-relative). See `DECISIONS.md` ADR-025. **461/461 tests now pass**, up from 337/339 at the trunk baseline.
6. **Built the Phase 8 (repo numbering)/"Phase 7" (external spec) Forecasting layer** on top of the consolidated trunk — see below.
7. **This session: merged `phase-9-risk-engine` and `phase-8-llm-market-intelligence`** onto that trunk — see above and `DECISIONS.md` ADR-030/ADR-031. All nine originally-fragmented phase branches are now on one trunk.

## Forecasting Layer (an earlier session's primary deliverable)

Built `backend/app/forecasting/` — pre-trained, zero-shot time-series forecasting as an information source alongside the Strategy Engine, never a trade trigger. Full research and rationale in `docs/model-selection.md`; architecture decisions in `DECISIONS.md` ADR-026 through ADR-029.

- **Selected model**: `amazon/chronos-bolt-small` (48M params, Apache-2.0) via the `chronos-forecasting` PyPI package, CPU-only, kept as an *optional* dependency (`pyproject.toml [forecasting]` extra — not in `requirements.txt`, not installed in CI). Chosen over Chronos-2, TimesFM, and Lag-Llama primarily on Amazon's own documented CPU-latency benchmarks (up to 250x faster than the original autoregressive Chronos); TimeGPT excluded outright as a paid API.
- **Baselines**: naive/drift/moving-average/SES, implemented as plain deterministic functions and also exposed as selectable `ForecastModel`s — the mandatory comparison points the task spec requires before any ML model can be considered useful in isolation.
- **`ForecastModel` interface** (`interface.py`): `initialize`/`validate_input`/`prepare_input`/`forecast`/`estimate_uncertainty`/`health_check`/`metadata`/`shutdown`. `docs/model-selection.md`/`schema.py` document exactly what "prediction interval", "uncertainty", "direction", and "confidence" each do and do not mean — never conflated.
- **Input pipeline**: built on the Strategy Engine's own look-ahead-safe `MarketDataWindow` (ADR-026) rather than inventing a third market-data representation — `market_data_adapter.py` is the one translation seam from `app.domain.market.Candle`. Explicit leakage tests (future-candle injection, gaps, staleness, unsupported horizons) all fail validation as required.
- **`ForecastAwareStrategy`** (`trading_evaluation.py`): the only integration point with the Strategy Engine — can downgrade an existing signal to HOLD (on filter REJECT or forecast-direction disagreement), never originate or upgrade one. `run_incremental_value_test` reuses the Strategy Engine's own no-look-ahead backtest runner to compare strategy-only vs. strategy+forecast over identical candles.
- **API**: `/api/v1/forecasting/{models,forecast,forecasts/{market},health}`. **Dashboard**: `/forecasting` (model/market/horizon selector, current price/direction/expected-return/uncertainty tiles, a custom SVG chart with a dashed prediction line + shaded interval band explicitly labeled "not realized price", predicted-steps/model-health/recent-forecasts tables).
- **Safety**: `tests/security/test_forecasting_isolation.py` proves no forbidden import (`app.exchanges`/`app.execution`/`app.services.credential_vault`), `Forecast` is frozen inert data, no credential-shaped fields, `ForecastAwareStrategy.generate_signal` is proven via AST inspection to construct only `SignalAction.HOLD`, no `live_trading_enabled` reference anywhere in the package.
- **Real bug found via manual browser verification** (not just unit tests): `ForecastingService` originally called blocking `ForecastModel`/registry methods synchronously inside an async FastAPI route handler — a slow/unreachable model load (reproduced live: `huggingface.co` is blocked in this sandbox) stalled the entire event loop indefinitely. Fixed by routing every blocking call through `asyncio.to_thread` with a bounded `asyncio.wait_for` (ADR-029); re-verified live that a hung model now resolves to a clean, visible error within the timeout window instead of hanging the UI.
- **Not done**: a true end-to-end weight download/inference against real Chronos-Bolt weights (`huggingface.co` blocked by this sandbox's network policy — ADR-028); measured real-world latency/memory/trading-value numbers for the model (only the adapter's own transformation logic is verified, via a mocked pipeline shaped like the real library's API); wiring `ForecastAwareStrategy` into any automated order-placement path (no Decision Pipeline exists yet — that's explicitly out of scope per the task's "don't bypass strategies" instruction).

138 of 600 backend tests are forecasting-specific (unit, integration, leakage, safety, reproducibility); 4 of 16 frontend tests cover the new `ForecastChart` component.

## Research Lab (a prior session's deliverable — external task label "Phase 11")

Built `backend/app/research/` — a Quantitative Research & Evaluation Laboratory determining whether the platform (Strategy Engine, Forecasting, AI Advisory, Risk Engine) has measurable predictive/trading value, reusing every one of those components rather than duplicating any of them. Full design: `docs/research-lab.md`; merge/design record: `DECISIONS.md` ADR-032.

- **Ablation ladder** (A baseline → B strategy → C strategy+forecast → D strategy+LLM → E strategy+forecast+LLM → F full-risk-controlled), each variant driven by the identical `BacktestRunner`/`DemoExecutionEngine` execution machinery (fees/slippage/spread/synthetic liquidity) real Demo Trading and ordinary backtests use.
- **No look-ahead**, enforced at three independent layers (structural `MarketDataWindow` validation, `MarketReplayEngine.window()` access-pattern, and an explicit integration test injecting wildly different future candles and proving the equity curve over the shared prefix is unaffected).
- **Chronological temporal splitting** + expanding/rolling **walk-forward evaluation**; 5 baseline strategies (buy-and-hold, no-trade, naive-momentum, SMA-crossover, naive-forecast) implemented as real `IStrategy`s.
- **Extended statistics**: drawdown-episode/tail-risk/trade-distribution/profit-concentration/exposure metrics beyond `app.backtesting.metrics`'s core suite, Monte Carlo trade-resampling, bootstrap confidence intervals, parameter sensitivity with an overfitting-risk flag — all following the existing "label unavailable, never fabricate" convention.
- **Research warnings** (survivorship bias disclosed unconditionally on every experiment; insufficient-sample/overfitting/multiple-testing/profit-concentration/backtest-forward-divergence flagged when detected, never hidden) and a **DB-backed experiment registry** (`dataset_versions`/`experiments`/`experiment_runs`/`experiment_metrics`/`experiment_trades`/`experiment_equity_points`/`experiment_warnings`/`experiment_artifacts`, migration `0004`) with immutable-once-started config and a reproducibility fingerprint.
- **API** (`/api/v1/research/*`), **CLI** (`python -m app.research.cli`), version-controlled **experiment configs** (`experiments/*.yaml`), and a minimal **dashboard** (`/research`, `/research/[id]`).
- **Critical safety/correctness tests pass**: `tests/security/test_research_isolation.py` (no exchange/credential/live-execution import; `ExperimentConfig` cannot authorize >100% capital deployment) plus the task-spec-named CRITICAL tests — leakage, deterministic-synthetic-market backtest, fee, slippage, drawdown, reproducibility (`tests/integration/test_research_critical.py`, `tests/unit/research/test_metrics_ext.py`), a full-ablation-ladder smoke test exercising the forecast/LLM/Risk-Engine wiring (`tests/integration/test_research_ablation_smoke.py`), and a DB-backed API round-trip test (`tests/integration/test_research_api.py`).
- **Real bugs found by this session's own tests before commit** (see `DECISIONS.md` ADR-032 for the full list): the `on_bar` hook was initially built but never passed to `BacktestRunner.run()` (no variant ever traded); `StrategyContext.as_of`/evidence timestamps read the optional, often-unset domain `Candle.close_time` directly instead of the always-resolved `MarketDataWindow.as_of`; the LLM evidence builder referenced a nonexistent `FeatureSet.atr_pct` field; `ForecastAwareStrategy` wrapping order meant `.initialize()` was called on the pre-wrap inner strategy, leaving the wrapper never initialized. All four are fixed and covered by regression tests.
- **Known limitations** (documented, not hidden — see `docs/research-lab.md` §11/§18): no live Forward-Test Runner exists yet (repo `ROADMAP.md` Phase 11, unstarted) so the backtest/forward-divergence check uses the most recent walk-forward out-of-sample window as an explicitly-labeled proxy; no object storage (reports stored inline in Postgres); no async job queue (experiment runs are synchronous, matching `POST /api/v1/backtests`); no per-trade regime tracking yet (regime-diversity warning conservatively reports 1); no frontend unit tests for the two new pages (covered by the backend API test instead).

## Explicitly NOT Done

- **No real exchange order placement anywhere** — `ExchangeProvider` has no order-placement method; `LIVE_TRADING_ENABLED` hard-clamped `False`; `LiveExecutionEngine` is a permanently disabled stub that raises unconditionally and imports nothing exchange-related. The Forecasting layer cannot reach this path either (see above).
- **No full Risk Engine gate on the actual order path** — `RiskEngine` (merged this session) is real but not wired in; `DemoExecutionEngine` still only consults `BasicDemoRiskGate`, which enforces only a Demo Account's own configured limits.
- **No RBAC/MFA/refresh-token rotation** — surveyed on `phase-3-auth-vault`, not merged (ADR-023).
- **No Forward Testing, Decision Pipeline signal aggregation, Portfolio/Analytics service, Notifications, Observability** — all still pending. AI Advisory (merged this session) exists but is not wired into an automated flow — see above.
- **No vectorized backtest mode** — only event-driven (bar-by-bar) backtesting exists, and there are still **two independent backtest runners** (Strategy Engine's own `run_backtest` vs. `app/backtesting/`'s `BacktestRunner`) that are not yet unified — the forecasting layer's incremental-value test uses the Strategy Engine's runner specifically (ADR-026).
- **Docker images not build-verified** — config-validated only (`docker compose config`); no Docker daemon in this session's sandbox.
- **No automated forecast/strategy/risk/AI-advisory-driven demo order placement** — `ForecastAwareStrategy` exists and is tested but isn't wired to `DemoAccountService`; the Risk Engine and AI Advisory layer are likewise not wired in; that's the Decision Pipeline's job (Phase 10, unstarted). The Research Lab's own `research/pipeline.py` wires all of these together, but only for historical/simulated *research* runs, never for live/demo order placement — it is not a substitute for the Decision Pipeline.
- **No live Forward-Test Runner** (repo `ROADMAP.md` Phase 11) — the Research Lab's backtest/forward-divergence check (`research/drift.py`) uses the most recent walk-forward out-of-sample window as an explicitly-labeled proxy instead. See `docs/research-lab.md` §11.

## Next Milestone

All six previously-fragmented branches — Decision Pipeline/Orchestrator, Forward Testing/Readiness, Research Lab, the branch that had already reconciled those two, and Production Infrastructure — are now on one trunk (`DECISIONS.md` ADR-041), on top of the nine branches an earlier consolidation already merged (ADR-020/030/031). Per `ROADMAP.md`'s dependency ordering, the honest next steps are:
1. **Run the full merged test suite as one and reconcile the counts** the source branches reported independently (1008/1008 on the Decision-Pipeline/Forward-Testing/Research-Lab lineage, 898/898 on the production-ops lineage) into one real number — see `TESTING.md` §8.
2. **Unify the two risk gates** (`BasicDemoRiskGate` vs. the fuller `RiskEngine`) — `DECISIONS.md` ADR-033 documents why they're still separate. This is now the single most important correctness gap: `DecisionPipeline`-originated orders (from `TradingOrchestrator`/`ForwardTestRunner`) go through the full `RiskEngine`, but orders placed directly via the Demo API still only go through `BasicDemoRiskGate` — a hard prerequisite before `ROADMAP.md` Phase 12 (Live Trading) can even be considered.
3. **An automated Live-eligibility promotion-policy workflow** on top of the Readiness Engine (`app/readiness/`) — the engine produces real, evidence-based gate results, and the Research Lab separately supports a *human-approved* `StrategyCandidate` workflow; neither automatically turns "all gates PASS for N days" into a Live-eligibility decision. Deliberately left as a human-reviewed judgment call — see `docs/forward-testing.md` §16 and `docs/research-lab.md`.
4. **Extend `app/ops/`'s watchdog** to supervise `TradingOrchestrator`'s and `ForwardTestRunner`'s background tasks, not just the heartbeat loop — the bot loop the watchdog was originally built in anticipation of now exists on this trunk.
5. **Authenticate the remaining open routers** — `/api/v1/ai/*`, `/api/v1/research/*`, `/api/v1/forward-testing/*`, `/api/v1/orchestrator/*` are still fully unauthenticated; only the Risk Engine's mutating endpoints gained admin auth.
6. **Finish Phase 1 — RBAC/MFA/refresh-token rotation** — reference designs exist on `phase-3-auth-vault`; still needs a deliberate merge (see `DECISIONS.md` ADR-023 for why it wasn't force-merged).
7. **Unify the two backtest runners** (Strategy Engine's `run_backtest` vs. `app/backtesting/`'s `BacktestRunner`) — still open.
8. **A general frontend dashboard** beyond Demo/Forecasting/Forward-Testing/Research (`ROADMAP.md` Phase 14) — the orchestrator's own bots are still API-only.
9. **Triage `docs/system-audit.md`'s remaining findings** — an independent, code-free audit pass merged onto this trunk alongside the others (its own `tests/{integration/test_e2e_system_audit,security/test_no_withdrawal_capability,security/test_risk_engine_not_wired_to_demo_execution}.py` are now part of the suite). Its CRITICAL-1 is the same risk-gate-unification gap as item 2 above; its remaining HIGH/MEDIUM/LOW findings (unauthenticated risk kill-switch at the time it was written — now fixed by the production-ops merge above —, concurrent-Postgres capital-accounting safety, no rate limiting at the time — also since addressed —, RBAC/MFA, and more) have not been individually re-verified against this now-larger trunk.

Confirm with the user before choosing which to start.

## Database Status

Alembic migrations `0001`–`0007` exist (renumbered during this merge — `DECISIONS.md` ADR-041 — from two colliding `0004`s: Forward Testing's and production-ops', the latter now `0007`). `0004` adds the Forward Testing/Readiness schema — see `DATABASE.md` §3.4. `0005` adds the Research Lab schema — see §3.5. `0006` adds an indexed `experiments.strategy_id` column and the `strategy_candidates` table — see §3.5. `0007` adds `system_heartbeats`/`alert_events` — see §3.6. All seven verified against sqlite (upgrade/downgrade/upgrade round-trip) in this session. Separately, on the branches that built `0001`–`0006` and (pre-renumbering) `0004`/ops respectively, each chain up to that point was independently run against a real local PostgreSQL 16 instance (upgrade/downgrade/upgrade) — **the fully-merged, renumbered `0001`–`0007` chain has not itself been re-run against Postgres yet.** TimescaleDB the extension itself has never been available in any session's sandbox (plain PostgreSQL 16 was, on the ops branch) — hypertable creation's graceful-degradation-to-plain-tables path was exercised there, not the hypertable path itself. Portfolio state itself is unchanged by any of Forward Testing/Research Lab/ops — a forward-test session trades through its own `demo_accounts` row, same tables every other demo account uses.

## API Status

Implemented and documented in `API_REFERENCE.md`: `/auth/*`, `/exchange/*`, `/account/*`, `/market/*`, `/health*` (`/health`, `/health/live`, `/health/ready`, `/health/detailed`, `/health/version`), `/demo/*`, `/backtests`, `/replay/*`, `/strategies`, `/signals/generate`, `/regimes/detect`, `/backtests/run` (the Strategy Engine's own stateless, in-memory endpoints — distinct from the persisted `/backtests` above), `/forecasting/{models,forecast,forecasts/{market},health}`, `/api/v1/risk/*` (config/profile, evaluate, exposure, circuit breakers, emergency stop, kill switch, audit — **mutating endpoints now require auth**, see `docs/risk-engine.md` §11), `/api/v1/ai/*` (analyze, decisions, budget — **still unauthenticated**; see `docs/llm-architecture.md` §14), `/api/v1/orchestrator/bots*` (**unauthenticated**), `/api/v1/forward-testing/*` (session CRUD/start/pause/resume/stop, decisions/metrics/reconciliation/alerts/readiness/report, authenticated; see `docs/forward-testing.md` §11), and `/api/v1/research/*` (experiments run/list/detail/report, compare, candidates/approve — authenticated and DB-persisted; see `docs/research-lab.md` §14).

## Deployment Status

CI (`.github/workflows/ci.yml`, gained a `security-scan` job on the production-ops branch), Docker (`infra/docker/`, prod compose overlay now `read_only`+`tmpfs`-hardened), and `docker-compose.yml`/`docker-compose.prod.yml` exist. Config-validated (`docker compose config`), not build-verified in this session's sandbox (no Docker daemon here; CI's own `docker-build` job does build for real on GitHub-hosted runners, and the production-ops branch's own sandbox separately had a working daemon). Local dev: `backend/requirements-dev.txt` + venv, `npm install` in `frontend/`. Forward-test sessions and the orchestrator's bots both run as background `asyncio` tasks inside the existing FastAPI process — no new service/worker required — but only forward-test sessions survive a process restart: `app/forward_testing/recovery.py` reattaches every RUNNING/PAUSED session on the next startup (see `docs/forward-testing.md` §2/§4). See `docs/production-demo-deployment.md` for the full deployment architecture and free-tier hosting analysis.

## Testing Status

**Not yet re-verified as one combined suite post-merge** — re-run before trusting any single number. Each figure below is what the source branch that built it reported on its own, narrower trunk:
- Decision Pipeline/Orchestrator/Forward Testing/Readiness/Research Lab/`StrategyCandidate` lineage: **1008/1008 backend tests passing**, 1 skipped (optional Chronos-Bolt dependency), 1 documented pre-existing flaky test under full-suite sqlite lock contention (`test_starting_twice_raises`, `DECISIONS.md` ADR-036). `ruff check`, `black --check`, `mypy app` clean. Frontend `next lint`/`tsc --noEmit`/`next build` all pass, including the "Strategy Candidates" dashboard panel.
- Production-ops lineage: **898/898 backend tests passing**, 1 skipped. `ruff check`, `black --check`, `isort --check-only`, `mypy app` clean. Frontend unchanged/not re-verified on that branch.
See `TESTING.md` §8 for the full breakdown and what needs re-running.

## Current Blockers

- **Test suite not re-verified together** post six-branch merge — see Testing Status above.
- No Postgres+TimescaleDB instance available in this session's sandbox to re-validate the fully-merged `0001`–`0007` migration chain (individual sub-chains were validated on their source branches' own sandboxes, not together).
- No Docker daemon available in this session's sandbox to build-verify the Docker images/compose stack (a prior source branch's sandbox did have one and used it).
- No cloud provider credentials available in any session's sandbox — `docs/production-demo-deployment.md`'s hosting recommendation is researched, not executed.
- CoinDCX's live documentation and public API remain unreachable in this session's network environment — the fee schedule used (`app/execution/fees.py`) is a documented placeholder, not a verified CoinDCX rate (`DECISIONS.md` ADR-016). A forward-test session's own `validate_start_preconditions` market-data check will correctly reject a start against the real `CoinDCXProvider` for the same reason — use `MockExchangeProvider` for manual verification, same as the automated test suite does.
- No WebSocket candle stream exists (CoinDCX WebSocket manager covers ticker/order-book only) — both the orchestrator's and the forward-test runner's `MarketPoller` use REST polling instead.
- `pip-audit`/`npm audit` (added to CI by the production-ops branch) both surfaced real outstanding dependency advisories, intentionally not mass-upgraded — see `CLAUDE.md` §9 and `ROADMAP.md` Phase 17.
- Open questions carried over: background job framework (Celery vs Arq), exact signal-aggregation weighting formula for the future Decision Pipeline beyond what `DefaultDecisionPolicy` already resolves for the agreement/stance-based mechanism actually adopted (`DECISIONS.md` ADR-032), frontend state-management library, production container orchestration target — see `DECISIONS.md` "Open Questions".

## How to Resume

1. Read `CLAUDE.md`, then this file, then `TASKS.md`, then `docs/strategy-engine.md`/`docs/risk-engine.md`/`docs/model-selection.md`/`docs/llm-architecture.md`/`docs/autonomous-demo.md`/`docs/forward-testing.md`/`docs/research-lab.md`/`docs/operations-runbook.md` depending which layer you're touching.
2. `cd backend && python3 -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"` (add `,forecasting` for the optional Chronos-Bolt dependency) then `pytest -q` to confirm the suite passes — this is the first real combined run since the six-branch merge, so treat any discrepancy from the individually-reported 1008/898 counts as expected until reconciled, not as a regression to panic about.
3. `cd frontend && npm install && npm run build` to confirm the frontend still builds.
4. Confirm scope with the user before starting the next phase — see "Next Milestone" above.
5. Do not assume the Risk Engine (`app/risk/`) is unified with `BasicDemoRiskGate`. Orders placed directly via the Demo API still only go through `BasicDemoRiskGate`; `DecisionPipeline`-originated orders (from `TradingOrchestrator`/`ForwardTestRunner`) separately run the full `RiskEngine` upstream. See `DECISIONS.md` ADR-030/ADR-033 and `RISK_ENGINE.md`.
6. Do not assume any capability is still missing just because an older doc section says so — Decision Pipeline, Orchestrator, Forward Testing, Readiness Engine, Research Lab, and production ops infrastructure are all now merged onto this trunk (`DECISIONS.md` ADR-041). Cross-check `CLAUDE.md` §3/§9 (updated by this merge) before trusting a stale claim elsewhere.
7. Do not assume a running bot has AI Advisory enabled by default — `ai_engine=None` unless explicitly injected when a bot is created; see `docs/autonomous-demo.md` §6.
8. Do not assume any frontend UI exists for the orchestrator — control is API-only today (`/api/v1/orchestrator/bots*`).
9. Do not assume a `StrategyCandidate` can reach `APPROVED_FOR_DEMO` without an explicit authenticated human approval call — see `docs/research-lab.md` and `DECISIONS.md` ADR-038.
10. Do not assume `app/ops/`'s watchdog supervises `TradingOrchestrator`/`ForwardTestRunner` — it still only supervises its own heartbeat loop.
11. `docs/system-audit.md` (from the merged `phase-14-system-audit-h8wz9f` branch) is a snapshot audit of the pre-merge trunk — its findings (mirroring several items above) have not been individually re-verified against this now-larger, six-branch-merged trunk.
