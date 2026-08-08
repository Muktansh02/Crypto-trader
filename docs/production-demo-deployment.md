# Production-Demo Deployment Guide

Status: **architecture verified locally, not live-deployed**. This session
(DECISIONS.md ADR-032) had no cloud provider credentials in its sandbox, so
everything below was validated as far as it *could* be without one:
`docker compose config` for both overlays, Alembic migrations run
end-to-end against a real local PostgreSQL 16 instance (not just sqlite —
see §7), a real backup/restore drill against that instance, and a manual
`uvicorn` smoke test including graceful SIGTERM shutdown. It was **not**
deployed to any actual hosting provider — no such credentials exist in this
environment. Treat §2's provider recommendation as researched guidance to
execute, not a completed deployment.

This document covers the **production-demo** environment only —
`ENVIRONMENT=production-demo`, `DEMO_ONLY=true`, `LIVE_TRADING_ENABLED=false`
always. There is no real-money environment (see DECISIONS.md ADR-032).

---

## 1. What actually needs to run 24/7

Per `ROADMAP.md`, the Decision Pipeline (Phase 10) and Forward Testing
(Phase 11) do not exist yet — there is no autonomous trading loop. What
*does* need to run continuously today:

- **The FastAPI backend** (`app/main.py`) — serves the API, runs the
  in-process heartbeat-under-watchdog loop (`app/ops/`), holds the
  in-memory Risk Engine / AI Advisory engine state.
- **PostgreSQL** — persistent, holds users/accounts/demo trading/backtest/
  forecast/heartbeat/alert data.
- **The frontend** (Next.js) — dashboard; stateless, can restart freely.
- **Redis** — optional. `RedisCache` fails soft if unreachable
  (`app/services/cache.py`) — it's a hot-cache for ticker/order-book data,
  never a system of record. Skip it on a free tier that doesn't offer one.

No separate worker/scheduler process exists to deploy — the heartbeat loop
is an `asyncio` task inside the API process itself (`app/main.py`'s
`lifespan`), not a second container. Once the Decision Pipeline exists,
whatever process runs its bot loop should reuse the same
`app/ops/watchdog.py::Watchdog` supervision mechanism this phase built and
proved against the heartbeat loop.

## 2. Free-tier hosting analysis

Task requirement: don't assume "free" means "suitable for 24/7." Evaluated
against what §1 actually needs (long-running process, no scale-to-zero,
persistent Postgres, no WebSocket requirement server-side today):

| Provider | Always-on on free tier? | Persistent Postgres (free)? | Notes |
|---|---|---|---|
| Render (free web service) | **No** — sleeps after 15 min idle | Free Postgres expires after 30 days | Sleeping kills the in-process heartbeat loop; a sleeping instance also can't be "24/7 demo trading" by definition. Unsuitable free; paid Starter ($7/mo) removes the sleep. |
| Railway (free/hobby) | **No** — usage-capped trial credit, not unlimited always-on | Same credit pool | Fine for short-lived testing, not a genuine 24/7 free commitment. |
| Fly.io | Partial — no free tier as of 2025+, usage-based with trial credit | Same | Reliable and cheap once paid, but not actually free. |
| Google Cloud Run | **No** — scales to zero by default; `min-instances=1` requires billing | Cloud SQL free tier doesn't exist | Same sleep problem unless paid. |
| **Oracle Cloud "Always Free" compute (Ampere A1, 4 OCPU/24GB)** | **Yes** — genuinely always-on, no time limit, no credit card drain | Self-hosted (this repo's own `docker-compose.prod.yml` + `timescale/timescaledb` image, backed by the free tier's included block storage) | The only option here that is actually free *and* actually 24/7. Cost: you own OS patching, and there is no managed-backup button — `scripts/backup_db.sh`/`restore_db.sh` (this phase) exist specifically to cover that gap. Setup is a VM + Docker, not a one-click PaaS deploy. |
| Neon / Supabase (managed Postgres free tier) + any of the above for the API | Depends on the API host chosen | **Yes** for the DB specifically, with automated backups included | A reasonable hybrid: managed Postgres (real backups, no VM to patch) paired with a paid-but-cheap always-on compute host for the API, since the free API-hosting options above all sleep. |

**Recommendation:** for a genuinely $0/month, genuinely 24/7 deployment,
self-host `docker-compose.prod.yml` on an Oracle Cloud Always-Free Ampere
VM. For less operational burden at a small ($5–7/mo) cost, pair Neon
(managed Postgres, free tier, real backups) with Render/Fly.io's cheapest
non-sleeping compute tier for the API and frontend. Either way the
container images and compose files are unchanged — see §4 for portability.

## 3. Environments

| Environment | `ENVIRONMENT` value | Purpose |
|---|---|---|
| Local dev | `development` | `docker-compose.yml`, hot-reload, placeholder secrets allowed |
| CI | `test` | GitHub Actions ephemeral runners, sqlite, fixed non-secret test keys |
| Demo | `demo` | A shared, non-production sandbox for manual QA against real market data, relaxed secret requirements |
| **Production-demo** | `production-demo` | The 24/7 target this document covers — real secrets, real Postgres, real HTTPS, still demo-only money |

There is deliberately no `production` value — `Settings._validate_environment`
(`app/core/config.py`) rejects anything outside these four (DECISIONS.md
ADR-032). `Settings.validate_startup_or_raise()` refuses to boot in `demo`/
`production-demo` with a placeholder JWT/vault secret, a sqlite
`DATABASE_URL`, or a wildcard CORS origin — see §5.

## 4. Portability

Nothing here is hard-coded to one provider:
- `infra/docker/{backend,frontend}/Dockerfile` — multi-stage, non-root
  `production` targets, with `HEALTHCHECK` directives.
- `docker-compose.yml` (dev) / `docker-compose.prod.yml` (overlay) — the
  prod overlay sets `read_only: true` + `tmpfs` mounts for both containers,
  `restart: always`, and no source bind-mounts.
- All configuration is environment variables (`backend/.env.example`) — no
  provider-specific config format to port.

Moving providers means: point `DATABASE_URL`/`REDIS_URL` at the new
instances, set the same env vars, run `docker compose -f docker-compose.yml
-f docker-compose.prod.yml up -d --build` (or the provider's equivalent of
"build this Dockerfile and run it").

## 5. Configuration & secrets

See `backend/.env.example` for the full list. Never commit a real `.env`.
Startup validation (`app/core/config.py::Settings.validate_startup_or_raise`,
called first thing in `app/main.py`'s lifespan) fails the process — loudly,
before it starts serving traffic — if, outside `development`/`test`:
- `JWT_SECRET_KEY` or `CREDENTIAL_VAULT_MASTER_KEY` is a known placeholder
  value (see `_KNOWN_PLACEHOLDER_SECRETS`).
- `CORS_ALLOWED_ORIGINS` contains `*`.
- `DATABASE_URL` is sqlite.

Secrets go through the platform's own secrets manager / env var injection
— never baked into the image, never in `docker-compose.prod.yml` itself
(which only sets non-secret flags like `ENVIRONMENT`; real secrets come
from `backend/.env`, git-ignored, or the platform's secret store). CoinDCX
and LLM provider keys are read server-side only (`app/core/config.py`,
`app/ai_advisory/config.py`) and are never sent to the frontend, logged, or
included in an LLM prompt — see `SECURITY.md` §2.

## 6. Database

Persistent PostgreSQL (+TimescaleDB where the provider supports the
extension — see §7) is required in `demo`/`production-demo`
(`validate_startup_or_raise` enforces this). Connection pooling/timeouts/
retry: `app/db/base.py::make_engine` (pool size/overflow/timeout/recycle,
all configurable via `DB_POOL_*` env vars) and `wait_for_db` (exponential
backoff up to `DB_CONNECT_MAX_RETRIES`, called once at startup before
anything else touches the database). If the database is never reachable,
the process fails to start rather than serving broken requests.

Migrations: `alembic upgrade head` is the explicit, required deploy step
outside `development`/`test` (`AUTO_CREATE_SCHEMA` auto-create is
force-skipped for `production-demo`, see `app/main.py`). Never hand-edit
the schema — every change goes through a new `backend/alembic/versions/*`
file. Rollback: `alembic downgrade -1` — every migration in this repo
(`0001`–`0004`) has a tested `downgrade()`.

## 7. Backups

`scripts/backup_db.sh [output_dir] [retention_days]` / `scripts/restore_db.sh
<file> --yes` — portable `pg_dump`/`pg_restore` wrappers, for use via cron
(self-hosted) or as a scheduled job on whichever platform is chosen, when
that platform doesn't provide managed automated backups itself (see §2's
provider table — only the Neon/Supabase option does out of the box).

**This session ran a real backup → simulated data loss → restore → integrity
check drill** against a local PostgreSQL 16 instance (not just sqlite):
created a user, dumped the database, deleted the user row, restored from
the dump, and verified the row count was back to 1. This is the first time
in this repo's history that Alembic migrations (`0001` through `0004`) and
a full backup/restore cycle have been verified against real PostgreSQL
rather than only sqlite — every prior session's docs said this was blocked
by "no Postgres in the sandbox"; this session's sandbox happened to have
`postgresql-16` installed. TimescaleDB itself was still not available (plain
Postgres 16, no `timescaledb` extension package) — the hypertable-creation
code path in migration `0001` is conditional on the extension being present
and degrades to a plain table when it isn't, which is exactly what happened
here, confirming that degradation path works as designed.

Backup safety: dumps never contain plaintext exchange/LLM credentials —
those are envelope-encrypted at rest (`app/services/credential_vault.py`);
the master key that could decrypt them lives only in the environment, never
in the database, so it's never in a dump either.

## 8. Monitoring, alerting, health

- `/api/v1/health` — liveness only.
- `/api/v1/health/ready` — dependency checks (DB, CoinDCX REST, risk engine,
  demo execution, operational state) + `ready_for_trading` boolean.
- `/api/v1/health/detailed` — heartbeat, watchdog restart count/escalation
  state, market-data stream health, recent alerts.
- `/api/v1/health/version` — app version, git commit, release id, schema
  head, risk-configuration version.

Point an orchestrator's liveness probe at `/health`, readiness probe at
`/health/ready`. Alerting: `app/ops/alerts.py::AlertService` — always logs +
persists to `alert_events`; an optional Telegram/Discord webhook activates
only if `ALERT_WEBHOOK_URL`/`ALERT_WEBHOOK_PROVIDER` are set (off by
default, zero cost). See `docs/operations-runbook.md` for what triggers an
alert and how to respond.

## 9. What was and wasn't verified this session

**Verified, with commands re-runnable by anyone:**
- `docker compose -f docker-compose.yml config` / `-f docker-compose.prod.yml config` — both parse and resolve cleanly.
- `alembic upgrade head` / `downgrade -1` / `upgrade head` against real PostgreSQL 16 — all four migrations round-trip.
- `scripts/backup_db.sh` / `scripts/restore_db.sh` — full backup → data-loss → restore → integrity-check drill against real PostgreSQL.
- `uvicorn app.main:app` boot → `/health` / `/health/ready` → `SIGTERM` → graceful shutdown log, against both sqlite and real PostgreSQL.
- Full backend test suite (898 tests) including the new Phase 12 gates/watchdog/heartbeat/alert tests.

**Not verified (no credentials/daemon in this sandbox):**
- An actual deployment to any hosting provider (§2's recommendation is researched, not executed).
- `docker build`/`docker compose up` end-to-end (no Docker daemon available — `docker compose config` was the closest available check).
- TimescaleDB hypertable creation specifically (plain PostgreSQL 16 was available, not the `timescaledb` extension).
- A real 24-hour soak test (see `docs/operations-runbook.md` for how to run one once deployed).
