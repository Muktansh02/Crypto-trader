# Disaster Recovery

Answers the task spec's explicit disaster-recovery questions. Cross-reference
`docs/production-demo-deployment.md` (deployment/backup mechanics) and
`docs/operations-runbook.md` (day-to-day procedures). Governing principle
throughout (`CLAUDE.md` §"Critical Safety Principle"): **any ambiguity about
capital, risk, execution, account state, market state, or database state
results in NO NEW ORDER.** Every scenario below is designed around that,
not around maximizing uptime at the cost of it.

---

## What happens if the server dies?

The process exits; in-memory state (Risk Engine config/circuit-breaker
state, AI Advisory cache/budget counters, `SystemStateService`'s
operational state, the market-data-freshness tracker) is lost — all of
that is documented, accepted, single-process, in-memory scope (see
`docs/risk-engine.md` §13, `docs/llm-architecture.md` §16). Durable state
(users, demo accounts/orders/positions/trades, backtests, forecasts,
heartbeats, alerts) is in PostgreSQL and survives.

On restart: `app/main.py`'s lifespan runs the full startup-recovery
sequence — validate config → connect DB with retry → verify/run migrations
→ rebuild the (now-empty) in-memory Risk Engine/AI Advisory/operational
state fresh → start the heartbeat watchdog. `SystemStateService` starts in
`NORMAL` (or `MAINTENANCE` if `MAINTENANCE_MODE=true`) — it does **not**
remember a pre-crash `HALTED` state, since that state was never persisted
(a known limitation, not an oversight — see
`docs/operations-runbook.md` "Known limitations"). Demo positions/orders in
the database are unaffected; nothing auto-resumes an in-flight action
because nothing in this codebase originates trades unattended in the first
place (no Decision Pipeline exists yet — DECISIONS.md ADR-032).

If the process is under a supervisor (`docker-compose`'s `restart: always`,
or the chosen platform's own process manager), it restarts automatically.
`app/ops/watchdog.py::Watchdog` additionally supervises the in-process
heartbeat loop specifically, with its own restart-limit/backoff/escalation
— see "What happens if the bot crashes?" below for the distinction.

## What happens if the database dies?

`wait_for_db` (startup) and `pool_pre_ping=True` (steady-state, in
`make_engine`) mean a DB outage surfaces immediately rather than as a slow
trickle of confusing 500s. `/health/ready`'s `database` check flips to
`error`, `ready_for_trading` flips to `false`. The heartbeat loop's own DB
check also fails — after `WATCHDOG_MAX_RESTARTS` restarts within
`WATCHDOG_RESTART_WINDOW_SECONDS`, the watchdog escalates:
`SystemStateService` is forced to `HALTED` and a `CRITICAL` alert fires
(`app/main.py`'s `_on_watchdog_escalation`). `SystemStateService.blocks_new_orders()`
being true means `DemoAccountService.place_order` refuses every new order
with a 503 (`TradingHaltedError`) — task spec "DATABASE FAILURE": "NO NEW
TRADES... DEGRADED or HALTED." Existing demo positions are not actively
"monitored" by a background process today (no such process exists — see
`docs/production-demo-deployment.md` §1), so there is nothing further to
protectively act on during the outage; there is also nothing that could act
on them, since every write path requires the same database.

Recovery: once the database is reachable again, the next heartbeat tick
succeeds, but `SystemStateService` does **not** auto-recover from `HALTED`
— an operator must explicitly call `POST /api/v1/risk/emergency-stop`-style
reset or restart the process (which re-initializes to `NORMAL`). This is
deliberate: an automatic silent recovery from a HALTED state is exactly the
kind of "ambiguity resolved optimistically" the safety principle above
forbids. See `docs/operations-runbook.md` "Recovering from HALTED."

## What happens if credentials expire?

CoinDCX/LLM provider API keys are read-only market-data/advisory
credentials in this codebase — nothing here can place a real order or move
funds regardless of credential validity (`LiveExecutionEngine` is a
permanently-disabled stub; see `tests/security/test_no_live_execution.py`).
An expired/revoked CoinDCX key surfaces as `AuthenticationError` from
`CoinDCXProvider`, mapped to a 502 by `main.py`'s `ExchangeError` handler —
the market client, and anything reading live quotes through it (including
`DemoAccountService._quote`), fails per-request rather than crashing the
process. An expired LLM key surfaces the same way inside the AI Advisory
engine's own provider-error handling (`docs/llm-architecture.md`) — the
platform is designed to keep functioning fully with the AI Advisory layer
disabled/failing (`DECISIONS.md` ADR-003).

## What happens if CoinDCX disconnects?

`app/services/market_health.py::MarketHealthTracker` marks the affected
symbol's data `STALE` once `MARKET_DATA_STALE_AFTER_SECONDS` elapses since
the last update. `DemoAccountService._raise_if_new_orders_blocked` refuses
new orders for that specific symbol (503) — task spec "MARKET DATA CIRCUIT
BREAKER." A symbol the tracker has never actively tracked reports `UNKNOWN`
rather than `STALE` and is **not** blocked by this check today — see the
method's docstring for why (nothing in the demo order path currently feeds
the tracker for REST-quoted symbols; only the WebSocket-driven
`MarketDataService` does). This is a documented gap, not a claim of full
coverage — closing it fully means wiring `MarketDataService` into every
demo-order symbol, which is beyond this phase's scope.

## What happens if the LLM provider fails?

By design, never blocks or delays a trade decision — `DECISIONS.md` ADR-003
and the AI Advisory layer's own acceptance criteria (`ROADMAP.md` Phase 9):
"Disabling the Advisory Layer entirely leaves the pipeline fully
functional." A timeout/error/budget-exhaustion surfaces as a failed
`/api/v1/ai/analyze` call; nothing downstream (Risk Engine, Demo Execution)
has any dependency on it succeeding. `LLM_ENABLED=false` or a missing API
key falls back to `MockLLMProvider` automatically — zero cost, zero
external calls, deterministic.

## What happens if the bot crashes?

There is no autonomous bot today (`DECISIONS.md` ADR-032) — "crash"
currently means the heartbeat loop's coroutine raising. `app/ops/watchdog.py`
restarts it with exponential backoff (`WATCHDOG_BACKOFF_BASE_SECONDS` up to
`WATCHDOG_BACKOFF_MAX_SECONDS`); if it crashes more than
`WATCHDOG_MAX_RESTARTS` times within `WATCHDOG_RESTART_WINDOW_SECONDS`, the
watchdog stops restarting it, escalates `SystemStateService` to `HALTED`,
and fires a `CRITICAL` alert — it does **not** retry forever (task spec
"PROCESS SUPERVISION": "prevent infinite rapid restart loops"). This exact
mechanism is what a future Decision Pipeline bot loop should be supervised
by — see `docs/production-demo-deployment.md` §1.

## What happens if deployment rolls back?

Every deploy is tied to an image built from a specific commit (the running
process reports it at `/health/version`'s `git_commit`). Rolling back means
redeploying the previous image tag. Database migrations in this repo are
additive-first where practical (new tables, not destructive column
changes) so a one-release-back code rollback does not require an immediate
matching schema rollback — but if a schema rollback genuinely is needed,
`alembic downgrade -1` is tested for every migration in this repo (`0001`
through `0004` all have working `downgrade()`s, verified in this session
against real PostgreSQL, not just sqlite). No automated rollback tooling
exists yet (no CD pipeline promotes deploys automatically) — a rollback is
today a manual "redeploy the previous image" action on whichever host is
chosen.

## Business continuity summary

| Failure | Detection | Automatic response | Manual step needed |
|---|---|---|---|
| Process crash | Container/process supervisor | Process restarts (`restart: always`) | None if state was already durable |
| Database down | `wait_for_db` / `pool_pre_ping` / heartbeat DB check | Watchdog escalates → `HALTED` after repeated failures → alert | Reset state to `NORMAL` once DB confirmed healthy |
| Market data stale (tracked symbol) | `MarketHealthTracker` | New orders for that symbol blocked (503) | None — auto-recovers once fresh data arrives |
| CoinDCX auth failure | `AuthenticationError` per request | Request fails (502); no crash | Rotate/renew credentials |
| LLM provider failure | Per-call error/timeout/budget guard | AI Advisory call fails; rest of platform unaffected | None required; investigate if persistent |
| Heartbeat loop repeatedly crashing | Watchdog restart-count tracking | Escalates to `HALTED` + `CRITICAL` alert after budget exceeded | Investigate root cause, reset state |
