# Forward Testing / Paper Trading

## 0. Scope note

This is `ROADMAP.md` Phase 11 (Forward Testing), built to that phase's own
acceptance criteria: continuous, real-time paper-trading validation of the
real Decision Pipeline against live market data, generating real-world
evidence for a Readiness Engine. The task that produced this module was
supplied under a much larger external spec (dashboard, forward-vs-backtest
comparison, drift detection, promotion policy, PDF reports, etc.). This
module implements the substantive, safety-critical core of that spec — a
real, continuously-running, DEMO-ONLY paper-trading loop wired through the
*existing* Decision Pipeline/Risk Engine/Demo Execution stack, plus a new
minimal Readiness Engine to consume its evidence — and deliberately does
**not** implement every item in the external spec. See §16 "Known
Limitations" before assuming this satisfies the full external spec.

**A discrepancy from the task brief, found and documented rather than
silently worked around:** the brief assumes a `ReadinessEngine` and
`docs/decision-pipeline.md` already exist in this codebase. Neither does —
verified by inspecting every branch in this repository's history (see
`DECISIONS.md` ADR-034). The real, closest-equivalent doc is
`docs/autonomous-demo.md` (the Decision Pipeline / Orchestrator, repo
`ROADMAP.md` Phase 10). The Readiness Engine here is new, built specifically
because Forward Testing's whole purpose is to generate evidence for it.

## 1. What this is

```
ForwardTestRunner (one per session, DEMO-ONLY)
    MarketPoller (per market/timeframe, reused from app/orchestrator/)
        -> on new closed candle
        -> freshness check (STALE_MARKET_DATA if too old)
        -> DecisionPipeline.evaluate() (reused, unmodified — app/decision_pipeline/)
            Strategy Signal -> [Forecast] -> [AI Advisory] -> Signal Aggregator
            -> RiskEngine.evaluate() (mandatory, non-bypassable gate)
            -> [if approved/reduced] DemoAccountService.place_order()
        -> ForwardTestDecision persisted (outcome, evidence, timing)

    Position monitor (interval timer, reused pattern from TradingOrchestrator)
    Reconciliation (interval timer) -> HALT on CRITICAL mismatch
    Analysis (interval timer) -> rolling metrics, drift, comparison, alerts
```

Forward Testing reuses, unmodified: `DecisionPipeline`, `RiskEngine`,
`DemoExecutionEngine`/`DemoAccountService`, `ForecastingService`,
`LLMIntelligenceEngine`, `app.orchestrator.market_poller.MarketPoller`,
`app.decision_pipeline.candle_adapter`, and
`app.backtesting.metrics.compute_performance_metrics`. See §2 for exactly
what's new.

This is **not** a backtest, not a replay, and not simulated future data —
every decision is made against real-time-polled market data (via the
existing `ExchangeReadOnlyClient`/`MockExchangeProvider` in tests), with no
information available past the decision's own `as_of` timestamp
(inherited for free from `MarketDataWindow`'s existing look-ahead guard).

## 2. What's new vs. `TradingOrchestrator`

`TradingOrchestrator` (`docs/autonomous-demo.md`) is *already* effectively
a forward-test runner in substance. Two genuine gaps made a dedicated
module necessary rather than just configuring a bot:

1. **Durable, restart-recoverable state.** `TradingOrchestrator`'s bots
   live only in `app.state.orchestrator_registry` (in-process,
   documented as lost on restart — §16 of `docs/autonomous-demo.md`).
   `ForwardTestSession` is a DB row (`forward_test_sessions`); its full,
   immutable configuration snapshot is persisted the moment it starts, and
   `app/forward_testing/recovery.py::recover_sessions()` reconstructs and
   reattaches every RUNNING/PAUSED session's background loops on process
   startup (wired into `app/main.py`'s lifespan).
2. **A richer decision journal, metrics/drift/reconciliation surface, and
   readiness evidence** than a bot's in-process-only `BotHealth` — see §5-§10.

## 3. Code map

- `backend/app/forward_testing/`
  - `models.py` — `ForwardTestSessionConfig` (pydantic, server-validated,
    structurally cannot express a live configuration — `mode:
    Literal["demo"]`), `ForwardTestSessionStatus` (CREATED/RUNNING/
    PAUSED/STOPPED/COMPLETED/FAILED/HALTED) with a checked transition
    graph, `ForwardTestOutcome`, `DriftState`, `ReconciliationStatus`,
    `AlertSeverity`, `DriftThresholds` (configurable, documented defaults).
  - `safety.py` — `assert_forward_test_demo_only()`, a fourth independent
    DEMO-ONLY layer on top of the three `docs/autonomous-demo.md` §5
    already documents.
  - `freshness.py` — pure `check_freshness()` function (task spec "DATA
    FRESHNESS").
  - `runner.py` — `ForwardTestRunner`: session lifecycle
    (start/pause/resume/stop), the candle-driven decision loop, position
    monitor, reconciliation loop, analysis loop (metrics/drift/comparison).
  - `metrics.py` — rolling-window (24h/7d/30d/all) + market/strategy/regime
    -scoped metrics, wrapping `app.backtesting.metrics.compute_performance_metrics`.
  - `reconciliation.py` — decision → order → fill → position → wallet
    cross-check.
  - `drift.py` — win-rate/consecutive-loss/drawdown-based
    NORMAL/WATCH/DEGRADED/HALTED classification.
  - `comparison.py` — forward-vs-backtest Sharpe divergence flag
    (`BACKTEST_FORWARD_DIVERGENCE`).
  - `alerts.py` — `ForwardTestAlertService` (log + persisted row; no
    external delivery — see §16).
  - `factory.py` — builds the full object graph (`RiskEngine`,
    `LLMIntelligenceEngine`, git commit) a runner needs, shared by the API
    and `recovery.py`.
  - `session_service.py` — session CRUD + `validate_start_preconditions`
    (task spec "START SESSION" steps 1-6).
  - `recovery.py` — restart recovery (§2).
  - `report.py` — JSON/CSV/HTML report generation.
  - `security_guard.py` — static import + forbidden-text scanner (task
    spec "LIVE SAFETY").
- `backend/app/readiness/` — the new Readiness Engine (§10).
- `backend/app/db/forward_test_repository.py` — persistence.
- `backend/app/api/v1/forward_testing_routes.py` — control + dashboard API.
- `backend/alembic/versions/0004_phase11_forward_testing_schema.py`.
- `frontend/src/app/forward-testing/` — dashboard (§12).

## 4. Session lifecycle

States: `CREATED -> RUNNING <-> PAUSED -> STOPPED`, with `RUNNING`/`PAUSED`
able to transition to `HALTED` (automatic, on reconciliation CRITICAL or
severe drift) or `FAILED`. `HALTED`/`STOPPED`/`COMPLETED`/`FAILED` do not
resume — a fresh session is required (task spec: "Keep historical results
immutable").

- **`start()`**: `assert_forward_test_demo_only()` first (structurally
  verified — `tests/security/test_forward_testing_demo_only.py`), then
  writes the session's full config snapshot (git commit, resolved risk
  configuration, forecast/LLM identifiers) — **written once, never
  updated** (task spec "EXPERIMENT IMMUTABILITY"). Preconditions
  (`session_service.validate_start_preconditions`) check: safety flags,
  database reachability, market data reachability (a real `get_ticker`
  call), and Risk Engine construction — failing any of these rejects the
  start with a clear reason rather than starting into a broken state.
- **`pause()`**: blocks new decisions; market-data collection, position
  monitoring, and reconciliation continue (task spec: "Continue: market
  data collection, health monitoring, metrics").
- **`resume()`**: resumes from persisted state; **never resets the
  portfolio** — the same method path is used by crash recovery.
- **`stop()`**: cancels background loops, persists the stop reason, leaves
  all historical rows untouched (append-only tables).
- **Automatic `HALTED`**: on a CRITICAL reconciliation mismatch or a
  DEGRADED→HALTED drift transition — "HALT NEW DEMO TRADES while
  preserving monitoring and historical evidence."

## 5. Decision loop, freshness, and non-trade outcomes

Every closed candle triggers, per configured strategy: a freshness check
(`market_data_freshness.max_staleness_seconds`, default 180s) against the
candle's own close time, then (if fresh) `DecisionPipeline.evaluate()`.
`ForwardTestOutcome` maps `DecisionOutcome` 1:1 for the pipeline's own
outcomes, plus forward-testing-specific pre-checks:

| Outcome | When |
|---|---|
| `NO_TRADE` | Strategy signal was HOLD |
| `HOLD` | Policy combination downgraded a directional signal |
| `INSUFFICIENT_CONFIDENCE` | Policy HOLD *and* evidence-agreement score below a threshold |
| `RISK_REJECT` | `RiskEngine` vetoed the proposal |
| `RISK_APPROVED_EXECUTED` / `RISK_REDUCED_EXECUTED` | Order placed |
| `EXECUTION_FAILED` | Risk-approved but the demo order call itself failed |
| `STALE_MARKET_DATA` | Freshness check failed — pipeline never called |
| `DUPLICATE_SUPPRESSED` | (reserved; structural dedup via the poller's high-water-mark already prevents this in practice) |

**Scope note on `LLM_UNAVAILABLE`/`FORECAST_UNAVAILABLE`:** `DecisionPipeline`
already swallows forecast/AI-advisory failures internally and simply
proceeds without them — it never raises, so these can't be distinguished
post-hoc as a *primary* outcome from "genuinely not needed" without deeper
pipeline instrumentation. The full evidence (including `ai_decision.status`)
is still captured in `ForwardTestDecision.evidence` for audit; only the
*primary* `outcome` column doesn't split this further. A future session
adding this distinction should extend `DecisionPipeline` itself, not just
this layer.

Every decision — traded or not — is persisted to `forward_test_decisions`
with full evidence (`TradeDecision.to_audit_payload()`), timing
(`market_observation_at`/`decision_at`/`order_at`/`fill_at`/
`execution_latency_ms`), and links to the session/strategy/forecast/LLM/risk
versions active at that moment.

## 6. Portfolio, accounting, and trade journal

A forward-test session trades through its own `DemoAccount` — the same
`VirtualLedger`/`Position`/`demo_trades` tables every other demo account
uses (no parallel portfolio implementation). The accounting identity
(`starting_capital + realized_pnl + unrealized_pnl - fees == portfolio_value`)
is therefore proven correct by construction (it's `VirtualLedger`'s own,
already-tested invariant) — `tests/integration/test_forward_testing.py::
test_accounting_equation_holds_after_a_trade` asserts it end-to-end via the
real ledger, not a reimplementation.

## 7. Metrics: rolling windows, sample-size awareness, breakdowns

`metrics.py` computes, on an interval timer (`metrics_refresh_interval_seconds`):
- Session-level metrics for `24h`/`7d`/`30d`/`all` windows.
- Per-market and per-strategy breakdowns (never aggregated into one
  misleading number — task spec "MARKET-BY-MARKET").
- A lighter-weight per-regime *decision-outcome-count* breakdown (not a
  P&L breakdown — `demo_trades` isn't linked to the regime observed at
  entry time; see the docstring on `compute_regime_decision_breakdown`
  for why this is a deliberate, documented scope reduction rather than a
  fabricated number).

Every scope carries `sample_size`/`insufficient_sample` — ratio metrics
(Sharpe/Sortino/win_rate/profit_factor) below `drift_thresholds.minimum_sample_size`
(default 20 trades) are flagged, never silently presented as reliable.

## 8. Reconciliation

`reconciliation.py::reconcile_session` checks: wallet arithmetic
non-negative/non-NaN, no negative position quantity, and every
executed-outcome decision references a real, existing order for that
account. `NORMAL`/`WARNING`/`CRITICAL`; `CRITICAL` halts the session. Runs
on an interval timer, deferred on its very first pass after `start()` (see
`runner.py::_reconciliation_loop`'s docstring — a just-started session has
nothing to reconcile yet, and this ordering also avoids a real, observed
sqlite (test/dev only) lock-contention failure mode when a session is
stopped again almost immediately after starting).

## 9. Drift and forward-vs-backtest divergence

`drift.py::evaluate_drift` compares a session's own recent trades against
its own earlier baseline — win-rate drop, consecutive-loss streak, and
drawdown — against `DriftThresholds` (documented defaults in `models.py`,
all configurable per session). `comparison.py` compares forward metrics
against a configured `baseline_backtest_id`'s stored results, flagging
`BACKTEST_FORWARD_DIVERGENCE` when the Sharpe delta exceeds
`sharpe_divergence_threshold`. Neither ever claims causality — "observed
incremental difference" only. No automatic retraining or parameter
adjustment exists anywhere in this module (task spec "NO AUTOMATIC
STRATEGY RETRAINING" / "NO PARAMETER SELF-OPTIMIZATION").

## 10. Readiness Engine (new)

`backend/app/readiness/` — built specifically for this phase (see §0).
`ForwardTestEvidenceProvider` (`evidence_provider.py`) pulls only
already-persisted rows (decisions, trades, reconciliation runs, market-data
events, alerts, metrics snapshots, baseline backtest) — it never recomputes
or infers evidence that isn't actually there. Eleven gates
(`gates.py`, task spec "READINESS GATES"): `forward_test`, `sample_size`,
`risk_violations`, `operational_reliability`, `recovery`,
`execution_reliability`, `model_health`, `drift`, `performance_stability`,
`regime_coverage`, `cost`. Every gate result is `PASS`/`WATCH`/`FAIL`/
`INSUFFICIENT_EVIDENCE` — **never a fabricated PASS when the underlying
evidence doesn't exist** (verified: `tests/integration/test_forward_testing.py::
test_readiness_insufficient_evidence_for_fresh_session`). `cost` is
*always* `INSUFFICIENT_EVIDENCE` today — no LLM spend is persisted per
session (`BudgetGuard` is in-process, per-`LLMIntelligenceEngine`-instance
only) — see §16.

Every `GateResult` carries full provenance (`source`, `source_id`,
`configuration_version`, `calculation_method`, `detail`) — task spec
"EVIDENCE PROVENANCE" — and is persisted append-only to
`readiness_evidence` (`ReadinessEngine.evaluate()`).

## 11. API

Mounted at `/api/v1/forward-testing` (`app/api/v1/forward_testing_routes.py`),
authenticated the same way every other endpoint is (`get_current_user`).

| Method | Path | Description |
|---|---|---|
| POST | `/sessions` | Create a session (validated `ForwardTestSessionConfig`), `CREATED` |
| GET | `/sessions` | List the caller's sessions |
| GET | `/sessions/{id}` | One session's config + live health (if running in this process) |
| POST | `/sessions/{id}/start` | Validates preconditions, `CREATED` -> `RUNNING` |
| POST | `/sessions/{id}/pause` \| `/resume` \| `/stop` | Lifecycle control |
| GET | `/sessions/{id}/decisions` | Decision journal (filterable by outcome) |
| GET | `/sessions/{id}/metrics` | Latest metrics snapshot per window/scope |
| GET | `/sessions/{id}/reconciliation` | Reconciliation run history |
| GET | `/sessions/{id}/alerts` | Alert history |
| GET | `/sessions/{id}/readiness` | Evaluates + returns all 11 readiness gates |
| GET | `/sessions/{id}/report?format=json\|csv\|html` | Full report export |

A session's live control endpoints (pause/resume/stop) require the runner
to be active *in this process* (`app.state.forward_test_registry`) —
recovered on startup, but a session RUNNING on a different replica isn't
reachable for control from this one (see §16 — no distributed coordination
exists here, matching the rest of this trunk's single-process design).

## 12. Frontend

`/forward-testing` (list + create form) and `/forward-testing/[id]`
(tabbed: Overview/Decisions/Metrics/Reconciliation/Alerts/Readiness),
following `demo/[id]/page.tsx`'s established pattern (plain
`useState`/`useEffect`, `WidgetCard`/`StatusBadge`, no state-management
library). Verified against a real running session (`MockExchangeProvider`,
real Decision Pipeline evaluations) in a real browser this session — see
`DECISIONS.md` ADR-034.

## 13. Reproducibility

Every session's `config_snapshot` (written once, at first start) records:
git commit (`factory.get_git_commit()`), the exact
`ForwardTestSessionConfig` (strategy IDs, forecast model ID, LLM model,
risk profile, thresholds), and the resolved `RiskConfiguration` snapshot
(`risk_configuration_snapshot`). This is the full "what produced this
result" record the task spec's "REPRODUCIBILITY" section calls for.

## 14. Safety

Four independent DEMO-ONLY layers (the three `docs/autonomous-demo.md` §5
already has, plus a fourth specific to this module):

1. `Settings.live_trading_enabled` — hard clamp (`app/core/config.py`).
2. `app.risk.config.LIVE_TRADING_ENABLED`/`DEMO_ONLY` — module constants;
   `RiskEngine.__init__` raises if ever violated.
3. `app.orchestrator.safety.assert_demo_only()` — reused directly.
4. `ForwardTestSessionConfig.mode: Literal["demo"]` — a live configuration
   is structurally impossible to construct, at the pydantic level, before
   any of the above three even run. `CreateSessionIn` (the API schema)
   mirrors this — a client sending `"mode": "live"` gets a `422`, not a
   silently-ignored field.

`tests/security/test_forward_testing_demo_only.py` proves all four,
including a full session lifecycle (create → start → stop, via the real
HTTP API) with the shared `AsyncHTTPClient.request` monkeypatched to raise
if ever called — the runner only ever reaches the injected
`ExchangeReadOnlyClient`/`MockExchangeProvider`.
`app/forward_testing/security_guard.py` statically scans the package for
forbidden imports (`app.execution.live_engine`, any `coindcx` module) and
forbidden text (`withdraw`, `withdrawal`, `wallet-send`).

## 15. Testing

`tests/integration/test_forward_testing.py` (26 tests) and
`tests/security/test_forward_testing_demo_only.py` (9 tests) — full
lifecycle, non-trade outcomes (`STALE_MARKET_DATA`, `NO_TRADE`), a real
BUY executing and updating the journal/portfolio, the critical accounting
test, reconciliation NORMAL/CRITICAL (incl. the halt), crash-recovery
(no duplicate trade, no corrupted balance across a simulated restart),
readiness INSUFFICIENT_EVIDENCE vs. evaluable gates, and the API-level
create/start/pause/resume/stop/live-rejection smoke tests. Run: `cd
backend && source .venv/bin/activate && pytest -q` (917/917 passing
including these, plus the pre-existing suite — see `TESTING.md`).

**A real, observed test-infrastructure issue, fixed, not just papered
over:** running several forward-test sessions' real background loops
back-to-back against sqlite (test/dev only — Postgres tolerates concurrent
writers via MVCC) intermittently raised `database is locked` and, more
subtly, could leave an aiosqlite background-thread connection orphaned
past its own test's event-loop teardown (the same underlying
aiosqlite/asyncio interaction `docs/autonomous-demo.md` §16 already
documents for the orchestrator, here made more likely by this module's
extra analysis/reconciliation loops). Fixed by: (1) `app/db/base.py`
setting a 30s sqlite busy-timeout unconditionally for sqlite URLs, (2)
deferring the reconciliation and analysis loops' *first* pass to after
their first interval (nothing to reconcile/analyze at t=0 on a
just-started session anyway), and (3) every test that spawns real
background tasks properly `await`-ing their cancellation (not just calling
`.cancel()`) before the test function returns. See `DECISIONS.md` ADR-034
for the full record, including what was tried and reverted (a per-runner
`asyncio.Lock` serializing all DB access, which did not reliably help and
measurably slowed tests down).

## 16. Known limitations

Deliberately out of scope for this session, in rough priority order for
whoever picks this up next:

- **No external alert delivery** — `ForwardTestAlertService` logs +
  persists; no email/Telegram/Discord/webhook integration exists (matches
  this trunk's own established pattern of not building infrastructure a
  single feature doesn't otherwise need — see `DECISIONS.md`'s "No object
  storage exists" / "No async job queue exists" notes elsewhere).
- **No persisted LLM cost per session** — the `cost` readiness gate is
  always `INSUFFICIENT_EVIDENCE`; `BudgetGuard` remains in-process/
  per-engine-instance only, unchanged from the AI Advisory layer's own
  existing limitation.
- **No distributed session control** — a session recovered on one process
  replica can't be paused/stopped from another; matches this trunk's
  single-process design throughout (no dedicated worker process for
  anything yet — `docs/autonomous-demo.md` §13's same open question).
- **`INSUFFICIENT_CONFIDENCE` vs. `HOLD` is a heuristic**
  (`_POLICY_HOLD_LOW_CONFIDENCE_THRESHOLD = 0.35` in `runner.py`), not a
  distinct `DecisionPipeline` outcome — see §5.
- **PDF report generation not implemented** — no PDF library exists in
  this repo's dependencies; task spec explicitly allows this ("PDF only if
  existing infrastructure supports it").
- **No LLM ablation pairing UI** — a caller can create two sessions with
  `use_ai_advisory` on/off and identical other config manually; there's no
  dedicated "paired experiment" concept or UI for it.
- **No baseline (buy-and-hold) session type** — a caller can approximate
  one by configuring a strategy that always holds; no dedicated baseline
  mode exists.
- **Regime P&L breakdown is decision-count-only, not P&L-based** — see §7.
- **CI/production has not been verified against Postgres** — every
  automated test in this session ran against sqlite (matching this
  trunk's existing convention); no Postgres+TimescaleDB instance was
  available in this sandbox (the same constraint every prior phase's
  documentation already records).
