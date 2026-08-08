# Operations Runbook

Day-to-day operational procedures for the production-demo environment. See
`docs/production-demo-deployment.md` for deployment/infra and
`docs/disaster-recovery.md` for failure-scenario reasoning.

---

## Daily / routine checks

1. `GET /api/v1/health/ready` — `ready_for_trading` should be `true`. If
   not, check `checks` for which component is failing.
2. `GET /api/v1/health/detailed` — heartbeat `recorded_at` should be recent
   (within `HEARTBEAT_INTERVAL_SECONDS * 2`, default 30s); `watchdog.escalated`
   should be `false`; `recent_alerts` should have nothing unexpected.
3. Disk usage on the Postgres volume — `docker-compose.yml`'s named volume
   or the platform's own storage metrics.

## Starting the platform

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
docker compose exec api alembic upgrade head   # explicit, required outside dev/test
```

`BOT_AUTOSTART` defaults to `false` and is currently inert — nothing reads
it yet, since no autonomous bot loop exists (DECISIONS.md ADR-032). This is
intentional, not a missing feature to "fix."

## Stopping the platform

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml stop
```

Sends SIGTERM. `app/main.py`'s lifespan `finally` block: forces
`SystemStateService` to `MAINTENANCE` (blocking any in-flight request from
starting a *new* order), cancels the heartbeat watchdog task, closes the
CoinDCX HTTP client, disposes the DB engine pool — in that order. Verified
this session via a live `uvicorn` SIGTERM test (startup → requests →
SIGTERM → `app_shutdown` logged).

## Maintenance mode

Set `MAINTENANCE_MODE=true` and restart, or (for the running process) drive
`app.state.system_state.set_state(MAINTENANCE, ...)` via a future admin
endpoint (not yet exposed over HTTP — today this is an env-var-at-startup
control only). While in `MAINTENANCE`: no new demo orders (503), dashboard/
read endpoints remain available, existing positions are still readable.

## Recovering from `HALTED`

`SystemStateService` does not auto-recover from `HALTED` (see
`docs/disaster-recovery.md` "What happens if the database dies?" for why).
Today, recovery is: confirm the underlying cause is actually fixed (DB
reachable, watchdog not still crashing), then restart the process — a fresh
`SystemStateService` starts in `NORMAL`. A live in-process reset endpoint
(without a restart) is a reasonable follow-up but doesn't exist yet.

## Emergency stop

`POST /api/v1/risk/emergency-stop` with `{"activate": true, "actor": ...,
"reason": ...}` — requires a valid bearer token (signature/expiry-checked
only, no DB round trip: `app/api/deps.py::require_authenticated_token`),
deliberately independent of database health so it stays reachable during a
DB outage (see that dependency's docstring). This blocks the `RiskEngine`'s
own `evaluate()` calls; it is a *separate* mechanism from
`SystemStateService`/`HALTED` above — the platform currently has two
independent kill mechanisms (task spec "the control path must be as
independent as reasonably possible" — redundancy here is intentional, not
duplication to clean up). See `docs/risk-engine.md` for the Risk Engine's
own kill switch (`POST /api/v1/risk/kill-switch`), which is separate again.

## Alerts

`app/ops/alerts.py::AlertService.emit` — always logs (structured JSON,
`alert_emitted` event) and persists to `alert_events`. A Telegram/Discord
webhook fires additionally if `ALERT_WEBHOOK_URL`/`ALERT_WEBHOOK_PROVIDER`
are configured; webhook delivery failures are caught and logged, never
raised back into the caller. Alerts currently fire on:
- Watchdog escalation (heartbeat loop repeatedly crashing) — `CRITICAL`.

Not yet wired to fire alerts automatically (a documented gap, not a claim
of completeness): daily-loss-limit/max-drawdown circuit breakers tripping
in the standalone Risk Engine, repeated LLM provider errors, repeated
CoinDCX errors. `AlertService` is generic and ready for these — wiring each
specific trigger is straightforward follow-up work, deliberately not done
speculatively per `CLAUDE.md` §11 ("prefer extending an existing module...
don't add ... for scenarios that can't happen" — these triggers don't fire
from any code path today since the Decision Pipeline that would generate
sustained trading activity doesn't exist yet).

## Backups

```bash
DATABASE_URL=postgresql://user:pass@host:5432/db ./scripts/backup_db.sh backups 14
```
Run on a schedule (cron, or the platform's scheduled-job feature) — see
`docs/production-demo-deployment.md` §7 for the free-tier providers that do
and don't include this automatically. Restore:
```bash
DATABASE_URL=postgresql://user:pass@host:5432/db ./scripts/restore_db.sh backups/crypto-trader-<ts>.dump --yes
```
`--yes` is mandatory and this is destructive (`pg_restore --clean`) —
never run against a database you don't intend to overwrite. Both scripts
were run end-to-end this session against a real PostgreSQL instance (backup
→ delete a row → restore → confirm the row count is back) — see
`docs/production-demo-deployment.md` §7 for the exact drill.

## Watchdog / heartbeat

`app/ops/watchdog.py::Watchdog` supervises the heartbeat loop
(`app/ops/heartbeat.py::heartbeat_loop`) with exponential backoff
(`WATCHDOG_BACKOFF_BASE_SECONDS` → `WATCHDOG_BACKOFF_MAX_SECONDS`) and a
restart budget (`WATCHDOG_MAX_RESTARTS` within
`WATCHDOG_RESTART_WINDOW_SECONDS`). Check `/health/detailed`'s `watchdog`
object for `restart_count`/`escalated`. A rising `restart_count` with
`escalated: false` means something is intermittently failing but staying
under budget — worth investigating before it does escalate.

## Rate limiting

`app/core/rate_limit.py::RateLimitMiddleware` — per-client-IP, per-path-
prefix sliding-window counters (`/api/v1/auth`, `/api/v1/risk`,
`/api/v1/ai`, default for everything else). Returns `429` with
`Retry-After: 60`. In-memory/per-process — a multi-instance deployment
would need this backed by Redis/shared state to be effective across
instances; documented limitation, not silently assumed away. Tune via
`RATE_LIMIT_*` env vars.

## 24-hour demo test

Infrastructure this phase added to support one, once actually deployed
(not run in this sandbox — no persistent always-on host available here):
1. Deploy, confirm `/health/ready` green.
2. Periodically poll `/health/detailed` — track heartbeat continuity,
   watchdog `restart_count`, `recent_alerts`, market-data stream staleness.
3. Watch process memory/CPU via the host/platform's own metrics — flag
   **POSSIBLE MEMORY LEAK** if RSS grows monotonically over the run with no
   plateau (task spec's own phrasing; do not claim a leak exists without
   this kind of trend, and do not claim none exists without having actually
   watched one).
4. At the end: confirm the same demo positions/orders exist as expected,
   no duplicate orders, no lost positions (task spec "crash test"/
   "duplicate order test" — see below for how those are tested statically
   today).

## Crash / duplicate-order / network-failure testing done this session

- **Duplicate order handling**: `DemoAccountService.place_order` requires a
  fresh DB-persisted `Order` row through `demo_repo`/the execution engine
  per call — there is no client-supplied idempotency key accepted, so two
  *identical* HTTP requests are still two distinct orders by design (matches
  `TESTING.md`'s documented concurrent-order test, which asserts two
  *simultaneous* orders against the same account both land correctly via
  the DB transaction's row lock — not that duplicates are deduplicated).
  This phase did not add client-side idempotency keys — flagged as a gap,
  not fixed, since it's a scope decision for whoever wires an automated
  order-originating caller (Decision Pipeline, Phase 10), which is the
  first caller that would actually need to retry-safely resubmit.
- **Fail-closed gates**: `tests/integration/test_phase12_gates.py` proves
  `HALTED`/`MAINTENANCE` operational state and stale market data both block
  new orders with a 503, and that recovery unblocks them again.
- **Watchdog crash recovery**: `tests/unit/test_ops_watchdog.py` proves
  restart-with-backoff, escalation after budget exhaustion, and that
  restarts outside the sliding window don't count toward escalation.
- **Real crash test not performed**: killing the live API/worker/market-data
  *processes* under load and observing recovery requires an actual running
  deployment, not a unit test — flagged as a `docs/production-demo-deployment.md`
  §9 "not verified" item, to run once real hosting exists.

## Known limitations

- `SystemStateService` is in-memory/single-process — a crash loses the
  current operational state (recovery: restarts to `NORMAL`, or
  `MAINTENANCE` if configured via env var).
- Rate limiting and the Risk Engine/AI Advisory engines are all in-memory/
  single-process — none of this is safe to run as multiple replicas behind
  a load balancer without further work (shared Redis-backed state).
- No automated alert wiring for Risk Engine circuit breakers / repeated
  provider errors yet (see "Alerts" above).
- No admin HTTP endpoint to toggle `MAINTENANCE`/reset `HALTED` without a
  process restart.
- `MarketHealthTracker`-based order blocking only covers symbols the
  WebSocket-driven `MarketDataService` actively tracks — see
  `docs/disaster-recovery.md` "What happens if CoinDCX disconnects?".
