# Autonomous Demo Trading Orchestrator

## 0. Scope note

This is `ROADMAP.md` Phase 10 (Decision Pipeline), built to that phase's own
acceptance criteria — combine Strategy, Forecasting, Advisory, and Risk
inputs into a single auditable decision, with full wiring from every
upstream signal source through the Risk Gate to Execution, and full audit
reconstructability. The task that produced this module was supplied under
an external label of "Phase 10: Autonomous Demo Trading Orchestrator" with a
much larger spec (multi-bot supervisor, full dashboard with a dozen
widgets, external alerting integrations, WebSocket push, forward-testing
promotion policy, experiment-immutability tracking, etc.). This module
implements the substantive, safety-critical core of that spec — a real,
continuously-running, DEMO-ONLY autonomous loop — and deliberately does
**not** implement every item in the external spec. See §16 "Known
Limitations" for the explicit list of what was scoped out and why, before
assuming this satisfies the full external spec.

## 1. What this is

The orchestrator connects the four previously-independent, individually
-testable layers this trunk already had — Strategy Engine, Forecasting,
Risk Engine, AI Advisory — into one continuously-running, DEMO-ONLY
automated flow:

```
MarketPoller (per market/timeframe)
    -> on new closed candle
    -> DecisionPipeline.evaluate() per configured strategy
        Strategy Signal
            -> [optional] Forecast (never a trade trigger)
            -> [optional, event-triggered] AI Advisory (never on a HOLD)
            -> DefaultDecisionPolicy.combine() (Signal Aggregator — reused,
               not reimplemented; see DECISIONS.md ADR-032)
            -> RiskEngine.evaluate() (mandatory, non-bypassable gate)
            -> [if approved/reduced] DemoAccountService.place_order()
               (+ deterministic stop-loss/take-profit bracket orders)
        -> TradeDecision, persisted as one ExecutionEvent audit record

Position monitor (interval timer)
    -> DemoAccountService.evaluate_open_orders() per open-position symbol
       (deterministic stop-loss/take-profit/trailing-stop — never LLM-gated)

Reconciliation (interval timer)
    -> internal-consistency check; HALTS new trades on mismatch
```

Before this module, all four layers existed and were each independently
reachable via their own API, but nothing tied them together — an operator
had to manually call `/signals/generate`, then manually decide whether to
place a demo order. This module makes that flow autonomous while keeping
every one of the underlying safety guarantees those layers already had.

## 2. Code map

- `backend/app/decision_pipeline/` — the actual decision logic, usable
  standalone (one `evaluate()` call = one decision), independent of the
  orchestrator's scheduling:
  - `candle_adapter.py` — translation + candle-finalization boundary
    between `app.domain.market.Candle` and
    `app.strategies.market_types.Candle`.
  - `models.py` — `TradeDecision`, `DecisionOutcome`.
  - `pipeline.py` — `DecisionPipeline.evaluate()`.
- `backend/app/orchestrator/` — the continuous loop around it:
  - `config.py` — `BotConfig`, `MarketConfig` (server-side validated).
  - `state.py` — `BotState` state machine, `BotHealth`.
  - `safety.py` — `assert_demo_only()`.
  - `market_poller.py` — `MarketPoller`, `detect_new_closed_candles()`.
  - `trading_orchestrator.py` — `TradingOrchestrator`.
- `backend/app/api/v1/orchestrator_routes.py` — control API, mounted at
  `/api/v1/orchestrator`.

## 3. `DecisionPipeline` — one evaluation, fully auditable

`DecisionPipeline.evaluate()` takes a market/timeframe/strategy and a
window of already-closed candles, and returns exactly one `TradeDecision`,
whatever the outcome:

| `DecisionOutcome` | Meaning |
|---|---|
| `NO_SIGNAL` | Strategy produced HOLD (or too little candle history) |
| `POLICY_HOLD` | Strategy+Forecast+LLM combination downgraded to HOLD |
| `RISK_REJECTED` | `RiskEngine` vetoed the proposal entirely |
| `RISK_APPROVED_EXECUTED` | Full requested size executed |
| `RISK_REDUCED_EXECUTED` | Partial size executed (Risk Engine reduced it) |
| `EXECUTION_FAILED` | Risk-approved but the demo order call itself failed |

Every one of these is persisted as one `ExecutionEvent` row
(`event_type="decision_pipeline_evaluated"`, keyed by the bot's demo
account) — `TradeDecision.to_audit_payload()` serializes the full chain:
the strategy signal, the forecast (if used), the AI decision (if used), the
policy outcome, and the risk decision. This is what makes every decision —
traded or not — reconstructable, per `ROADMAP.md` Phase 10's acceptance
criterion.

### 3.1 The "Signal Aggregator" is reused, not reimplemented

`ROADMAP.md` Phase 10 calls for a "Signal Aggregator with configurable,
documented weighting/voting scheme." Rather than inventing a new weighted
-sum formula, `DecisionPipeline` reuses `app.ai_advisory.policy.DefaultDecisionPolicy`
— already built (Phase 9/"Phase 8") specifically to combine a deterministic
strategy signal with an LLM opinion, with the exact ADR-004 guarantee this
needs (an LLM-only signal is never sufficient; conflict always resolves to
HOLD). Forecast agreement is already folded into
`app.ai_advisory.agreement.compute_agreement()`'s scoring the same way.
This is a deliberate design decision — see `DECISIONS.md` ADR-032 — not an
oversight; a bespoke numeric-weight aggregator was considered and rejected
as duplicate logic against an already-tested, already-correct policy.

### 3.2 Risk Engine integration

The full `RiskEngine` (not just `BasicDemoRiskGate`) is now genuinely in
the loop for any order the orchestrator places — this is the concrete
wiring `RISK_ENGINE.md`/`DECISIONS.md` ADR-030 flagged as still missing.
`DecisionPipeline` builds a real `RiskDecisionContext` (signal, position,
current price, a real bid/ask spread from the injected market client where
available, evidence-agreement score) and calls `RiskEngine.evaluate()`
itself, *before* calling `DemoAccountService.place_order()` — it does not
inject a custom `RiskGate` into `DemoExecutionEngine` (that would require
either enriching `RiskCheckContext` with a full `Signal`, which
`DemoExecutionEngine.submit_order`'s existing contract doesn't carry, or
changing already-tested execution code; see the code comment in
`pipeline.py::_build_risk_context` for the full reasoning). `BasicDemoRiskGate`
therefore still also runs, inside `DemoExecutionEngine`, as a second,
narrower affordability check — defense in depth, not a conflict. The two
gates are still not *unified* into one; see §16.

Real bid/ask spread is read via `ExchangeReadOnlyClient.get_order_book`
when a market client is injected; falls back to a documented placeholder
(0.05%) otherwise — same pattern as `app/execution/fees.py`'s placeholder
fee rate (`DECISIONS.md` ADR-016).

### 3.3 Stop-loss / take-profit are deterministic, never LLM-gated

If the Risk Engine's decision carries a `stop_loss`/`take_profit` (derived
from the strategy signal, never from the LLM), `DecisionPipeline` places
separate `STOP_LOSS`/`TAKE_PROFIT` exit orders alongside the entry, using
the same `DemoAccountService.place_order` primitive a human would use. Once
placed, these are monitored and triggered by the existing
`DemoExecutionEngine`/`app/execution/stops.py` machinery — the AI Advisory
layer and the LLM are never consulted for an exit decision.

## 4. `TradingOrchestrator` — the continuous loop

### 4.1 Bot lifecycle

Explicit states (`app/orchestrator/state.py`), a checked transition graph
(mirrors `app/execution/state_machine.py`'s pattern):

```
STOPPED -> STARTING -> RUNNING <-> PAUSED
                          |    \        \
                          |     -> DEGRADED
                          v            |
                       HALTED <--------+
                          |
                    SHUTTING_DOWN -> STOPPED
```

- `start()`: calls `assert_demo_only()` first (see §5), spawns one
  `MarketPoller` per configured (market, timeframe), a position-monitor
  loop, and a reconciliation loop.
- `pause()`/`resume()`: stops new decision evaluation while paused; the
  position monitor and reconciliation loop keep running (protective exits
  are never paused).
- `stop()`: cancels all background tasks, preserves open positions (never
  auto-closes them), returns to `STOPPED`.
- `emergency_stop(actor, reason)`: blocks all new entries immediately *and*
  activates the real `RiskEngine.state.emergency_stop` controller — every
  other consumer of that `RiskEngine` instance is halted too, not just this
  orchestrator's own loop. Requires an explicit `reset_emergency_stop()`;
  never auto-clears.

### 4.2 Market data loop

No WebSocket candle stream is wired into this trunk yet (the CoinDCX
WebSocket manager exists for ticker/order-book, not OHLCV candles — see
`DECISIONS.md` ADR-009/ADR-013), so `MarketPoller` polls
`ExchangeReadOnlyClient.get_candles` on `BotConfig.poll_interval_seconds`
(minimum 5s — deliberately not aggressive). New closed candles are detected
via a per-(market, timeframe) high-water-mark on candle close time
(`detect_new_closed_candles`, a pure function, independently unit-tested) —
an in-progress candle is never treated as finalized
(`app.decision_pipeline.candle_adapter.is_closed`), and re-polling the same
window never re-triggers the callback (duplicate market events are
suppressed structurally, not by a fragile timing assumption).

### 4.3 Decision deduplication, cooldown, and daily trade cap

- Each `Signal.fingerprint()` is tracked (strategy+market+action+minute
  bucket) for inspection; actual duplicate suppression is structural — the
  same closed candle never re-triggers `_on_new_candles` because the
  poller's high-water-mark has already advanced past it.
- `BotConfig.cooldown_seconds_after_exit`: after a position closes (a fill
  from `evaluate_open_orders`, i.e. a stop-loss/take-profit/manual close),
  that (market, strategy) pair is on cooldown before a new entry is
  considered.
- `BotConfig.max_trades_per_day`: a hard cap on executed decisions per
  calendar day (UTC), checked before every evaluation.

### 4.4 Health & error handling

`BotHealth` (`app/orchestrator/state.py`) tracks last-event timestamps
(market, strategy evaluation, forecast, AI analysis, risk evaluation,
order, fill), running counters (decisions evaluated, orders placed), and
error state (`last_error`, `consecutive_errors`). A run of
`max_consecutive_errors_before_halt` (default 5) consecutive decision
-evaluation errors moves the bot to `DEGRADED` — it keeps running (position
monitor/reconciliation continue) but stops evaluating new decisions until
manually paused/resumed or restarted. A reconciliation mismatch (negative
or NaN wallet figures) moves the bot straight to `HALTED`.

Per-loop failures (a single poll, a single decision evaluation, a single
position-monitor pass) are caught and logged, never allowed to crash the
loop itself — matching the task's "one bad callback must not kill the
poller" requirement.

## 5. Safety — enforced at multiple layers

1. `app/core/config.py::Settings.live_trading_enabled` — hard-clamped
   `False` regardless of the `LIVE_TRADING_ENABLED` env var (pre-existing,
   Phase 1).
2. `app/risk/config.py::LIVE_TRADING_ENABLED` — a separate module constant;
   `RiskEngine.__init__` raises if it's ever `True` (pre-existing, Phase
   5/"Phase 9").
3. `app/orchestrator/safety.py::assert_demo_only()` — a third, independent
   check, called as the literal first statement of
   `TradingOrchestrator.start()` (verified by a structural test, not just a
   docstring claim — `tests/security/test_orchestrator_demo_only.py`).
4. No code path in `app/orchestrator/` or `app/decision_pipeline/` imports
   `app.execution.live_engine` or any `app.exchanges.coindcx` module
   directly (only `ExchangeReadOnlyClient`, which has no order-placement
   method at all) — proven by static AST analysis in the same test file.
5. A full bot lifecycle (create → start → one decision cycle → stop) is
   run against the real app with the shared HTTP transport
   (`app.services.http_client.AsyncHTTPClient.request`) monkeypatched to
   raise if ever called — the orchestrator never reaches outside the
   injected `ExchangeReadOnlyClient`/`MockExchangeProvider` in that test.

There is no withdrawal, transfer, or wallet-send capability anywhere in
this module (or the codebase) — see `SECURITY.md`.

## 6. API

Mounted at `/api/v1/orchestrator` (`app/api/v1/orchestrator_routes.py`),
behind the same JWT auth every other authenticated endpoint uses:

| Method | Path | Description |
|---|---|---|
| POST | `/bots` | Create a bot (server-side-validated `BotConfig`), `STOPPED` |
| GET | `/bots` | List the caller's bots + health |
| GET | `/bots/{id}` | One bot's config + health |
| POST | `/bots/{id}/start` | `STOPPED`/`HALTED` -> `RUNNING` |
| POST | `/bots/{id}/pause` | `RUNNING`/`DEGRADED` -> `PAUSED` |
| POST | `/bots/{id}/resume` | `PAUSED` -> `RUNNING` |
| POST | `/bots/{id}/stop` | -> `STOPPED`, preserves positions |
| POST | `/bots/{id}/emergency-stop` | Immediate halt + real RiskEngine emergency stop |
| POST | `/bots/{id}/reset-emergency-stop` | Explicit reset, required before resuming |
| GET | `/bots/{id}/decisions` | Recent `TradeDecision` audit records |

Bots live in `app.state.orchestrator_registry` (in-process only, keyed by
`bot_id`) — a process restart loses running bots but never demo account
state, which is entirely DB-backed. On app shutdown, every registered bot's
`stop()` is called so background tasks don't leak past the process
lifetime.

## 7. Multi-bot support

Each `TradingOrchestrator` is fully isolated: its own `BotConfig`
(including its own `demo_account_id`), its own `RiskEngine` instance (own
capital, own circuit breakers, own kill switch), its own `DecisionPipeline`.
Multiple bots can run concurrently against different demo accounts. There
is no shared/global bot supervisor beyond the per-app `orchestrator_registry`
dict — see §16 for what a fuller multi-bot system would still need.

## 8. Testing

- `backend/tests/unit/orchestrator/` — pure-function tests for candle dedup
  (`test_market_poller.py`), the state machine (`test_state.py`), and
  `BotConfig` validation (`test_config.py`).
- `backend/tests/integration/test_decision_pipeline.py` — end-to-end
  `DecisionPipeline.evaluate()` against the real app: a genuine BUY
  executing with bracket orders, a HOLD producing no order, a kill-switch
  rejection, and a DCA signal correctly rejected for lacking a required
  stop-loss (proving the Risk Engine gate is genuinely in the loop).
- `backend/tests/integration/test_trading_orchestrator.py` — full lifecycle
  (start/pause/resume/stop/emergency-stop/reset), a real decision cycle
  updating `BotHealth`, and the position-monitor/reconciliation loops
  running without error.
- `backend/tests/security/test_orchestrator_demo_only.py` — the layered
  safety proofs from §5.

Run: `cd backend && source .venv/bin/activate && pytest -q` (see
`TESTING.md` §5).

## 9. Configuration

`BotConfig` (`app/orchestrator/config.py`) is a pydantic model, validated
server-side on every construction — a caller cannot bypass range/type
checks via the API:

- `markets`: capped at 5 *enabled* markets by default
  (`_MAX_MARKETS_DEFAULT_LIMIT`) — the default configuration stays
  conservative per the task spec; raising this is a deliberate code change,
  not a config value.
- `strategy_ids`: validated against `app.strategies.registry.default_registry()`
  — an unknown strategy id is rejected at construction.
- `poll_interval_seconds` (5s–1h), `position_monitor_interval_seconds`
  (5s–10m), `reconciliation_interval_seconds` (30s–1h): bounded, so a
  misconfigured bot can't hammer the exchange or the DB.
- `max_trades_per_day`, `cooldown_seconds_after_exit`,
  `max_consecutive_errors_before_halt`: the loss/frequency controls the
  task spec calls for at the orchestrator level (in addition to the Risk
  Engine's own order-frequency/circuit-breaker limits).

## 10. Demo account reset

Not new: `DemoAccountService.reset_account` (Phase 6) already exists and is
unchanged — resetting a demo account a bot is attached to does not
automatically stop the bot; stop it first (`POST /bots/{id}/stop`) if
resetting an account with a running bot attached, since the bot's next
poll cycle will otherwise operate against a just-reset account mid-flight.
This ordering is not currently enforced by the API (see §16).

## 11. Forward testing

This module *is* effectively a forward-test runner in the sense that
matters most: DEMO execution against real (polled) market data. It does
not yet implement `ROADMAP.md` Phase 11's own additional scope — a
promotion policy engine gating Live-eligibility on minimum
duration/performance/risk-compliance thresholds, or a dedicated "Forward
Test Mode" distinct from a regular bot run. A bot pointed at a real market
with `use_forecast`/`use_ai_advisory` enabled and left running *is* a
forward test in substance; formalizing that as its own mode with reporting
is future Phase 11 work.

## 12. Observability

Structured logs (`structlog`, matching the rest of this codebase) at each
lifecycle transition, each decision outcome, and each error, with `bot_id`
in every log line's `extra`. `BotHealth.to_dict()` is the metrics surface
today (polled via `GET /bots/{id}`, or `/health` on the whole bot); no
separate metrics/observability pipeline (Prometheus, StatsD, etc.) exists —
see §16.

## 13. Deployment

No new services — the orchestrator runs as background `asyncio` tasks
inside the existing FastAPI process (`uvicorn`), not a separate worker.
This means: no new Docker service is required, but also that bots do not
survive a process restart (see §6) and that a single slow decision
evaluation shares the same event loop as every HTTP request the API
server handles (mitigated by keeping poll intervals conservative — see
§9 — and by every blocking call in the pipeline already being `async`).
A future session moving this to a dedicated worker process (Celery/Arq —
still an open `DECISIONS.md` question) would remove that coupling.

## 14. Alerting

No external alerting integration (email/Telegram/Discord/web push) exists.
The internal notification surface today is the structured log stream plus
the `decisions` audit endpoint — an operator watching logs or polling
`GET /bots/{id}` sees every state transition and decision outcome. Adding
a real notification channel is additive, out-of-scope-for-this-session
follow-up work (the task spec explicitly allows deferring paid services).

## 15. Do not claim profitability

Nothing in this module has been run against real market data for any
meaningful duration. No performance claim ("profitable", "best strategy",
"highest profitability") is made or should be inferred from its existence
— see `CLAUDE.md`'s explicit instruction on this point. Any real evaluation
requires an actual forward-test run, tracked and reported per §11's future
scope, not asserted here.

## 16. Known limitations

Deliberately out of scope for this session, in rough priority order for
whoever picks this up next:

- **The two risk gates are still not unified.** `BasicDemoRiskGate`
  (inside `DemoExecutionEngine`) and the full `RiskEngine` (called by
  `DecisionPipeline` before `DemoExecutionEngine` is ever reached) both run
  on every orchestrator-originated order, but they are two separate checks
  glued together at the `DecisionPipeline` level, not one gate. See §3.2.
- **No WebSocket candle stream.** `MarketPoller` polls REST on an interval;
  a real low-latency deployment would prefer the CoinDCX WebSocket feed for
  candles specifically (ticker/order-book WS already exists, per
  `app/exchanges/coindcx/websocket.py`, but isn't used by this module).
- **No frontend dashboard.** This session did not build the elaborate
  multi-widget dashboard (trade journal UI, AI decision inspector, live
  price ticker, equity chart, etc.) the external task spec describes —
  only the backend API. See `TASKS.md` for this as an explicit open item.
- **No WebSocket/SSE push to a frontend** — `GET /bots/{id}` must be
  polled; there is no live-update mechanism anywhere in this trunk yet
  (confirmed absent in both backend and the existing demo/forecasting
  dashboard pages before this session).
- **No dedicated multi-bot supervisor UI/API beyond the per-process
  registry** — listing/starting/stopping works, but there's no bot-vs-bot
  resource budgeting, priority scheduling, or cross-bot dashboard.
- **No experiment-immutability tracking** (`BotConfig.experiment_id` exists
  as a field but nothing snapshots/locks configuration once an experiment
  "begins," per the task spec's research-mode requirement).
- **No external alerting integrations** — see §14.
- **No crash-recovery reconciliation beyond the periodic internal-
  consistency check** (§4.4) — a process restart loses in-flight
  `BotHealth`/task state; the DB-backed demo account state itself is
  unaffected and correct, but there's no "recover and resume the exact bot
  configuration that was running" flow (a bot must be re-created and
  re-started after a restart).
- **A benign aiosqlite/asyncio test-teardown warning** can occasionally
  appear when the full test suite runs (`PytestUnhandledThreadExceptionWarning`,
  "Event loop is closed" from an `aiosqlite` background thread finishing a
  DB call after its test's event loop already closed). Traced to a
  background orchestrator task being cancelled mid-flight through an
  aiosqlite executor thread during test teardown — not observed to cause
  test failures, incorrect state, or a resource leak; specific to the
  aiosqlite test backend's threading model, not necessarily present with
  the production `asyncpg` driver. Not fixed in this session; flagging for
  whoever next touches orchestrator shutdown/test teardown.
- **Rate/latency numbers are unmeasured** — no load testing, no measured
  end-to-end decision latency under real network conditions (only local,
  in-memory `MockExchangeProvider` test runs).
