# DEPLOYMENT.md — Deployment Guide

Status: **local dev + CI fully implemented and verified; a production-demo deployment architecture is implemented and locally verified but not yet executed against a real hosting provider** (no provider credentials in any session's sandbox so far). See `docs/production-demo-deployment.md` for the full production-demo deployment guide (free-tier hosting analysis, secrets, backups, monitoring), `docs/disaster-recovery.md` for failure-scenario procedures, and `docs/operations-runbook.md` for day-to-day operations. This file stays the short index; those three own the depth. There is deliberately no real-money "production" environment anywhere in this repo — see `DECISIONS.md` ADR-032.

---

## 1. Environments

| Environment | `ENVIRONMENT` value | Purpose | Infra |
|---|---|---|---|
| Local Dev | `development` | Individual development | `docker-compose.yml` on a developer machine |
| CI | `test` | Automated test/build on every PR | GitHub Actions ephemeral runners |
| Demo | `demo` | Shared manual-QA sandbox against real market data, no real funds | Same topology as production-demo, smaller scale |
| Production-demo | `production-demo` | The 24/7 demo-trading target — real secrets, real Postgres, real HTTPS, still demo-only money | `docker-compose.prod.yml` overlay, self-hosted or a paid always-on host — see `docs/production-demo-deployment.md` §2 |

There is no `production` (real-money) value — `Settings._validate_environment` rejects it (`app/core/config.py`, `DECISIONS.md` ADR-032). Real-money Live trading is `ROADMAP.md` Phase 12, unstarted, gated behind Phases 5/6/10/11 (see that phase's own note about the unrelated external task label "Phase 12").

## 2. Local Development

**Implemented and verified.** Two paths:

```bash
# Path A: docker-compose (recommended — matches production topology)
docker compose up -d --build
# Brings up postgres (TimescaleDB image), redis, api (hot-reload), frontend (hot-reload).

# Path B: bare venv/npm (faster inner loop, no containers)
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
export DATABASE_URL="sqlite+aiosqlite:///./dev.db"      # or a real postgresql+asyncpg:// URL
export JWT_SECRET_KEY="<generate a real secret>"
export CREDENTIAL_VAULT_MASTER_KEY=$(python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
export CORS_ALLOWED_ORIGINS="http://localhost:3000"
uvicorn app.main:app --reload --port 8000
# Schema auto-creates on startup outside ENVIRONMENT=production-demo/production (DECISIONS.md ADR-010).

cd frontend
npm install
cp .env.example .env.local
npm run dev
```

No Redis is required to boot the API — `RedisCache` (`app/services/cache.py`) fails soft if Redis is unreachable, since it's a hot-cache only, never a system of record.

Startup validation (`app/core/config.py::Settings.validate_startup_or_raise`, `app/core/config.py`) refuses to boot outside `development`/`test` with placeholder secrets, wildcard CORS, or a sqlite `DATABASE_URL` — see `docs/production-demo-deployment.md` §5.

## 3. CI Pipeline (Implemented — `.github/workflows/ci.yml`)

Runs on every PR and push to `main`:
1. `backend-lint` — `ruff`, `black --check`, `isort --check-only`, `mypy app`.
2. `backend-test` — `pytest -q --cov=app` (898 tests as of the external "Phase 12" session).
3. `frontend-lint` — `next lint`, `tsc --noEmit`.
4. `frontend-test` — `vitest`.
5. `frontend-build` — `next build`.
6. `security-scan` (added this session) — `pip-audit` (backend, advisory-only for now — real outstanding advisories exist, see `CLAUDE.md` §9), `npm audit` (frontend, same), `gitleaks` (secret scan).
7. `docker-build` — builds both `production`-target images for real on GitHub-hosted runners (which have a Docker daemon, unlike every session's own sandbox so far), plus `docker compose config` validation for both the dev and prod-overlay compose files.

A PR cannot merge with a red pipeline (dependency-audit/secret-scan steps are currently informational, not blocking — see `CLAUDE.md` §9 for why).

## 4. Production-Demo Deployment (Implemented, locally verified; not yet executed against a real host)

See `docs/production-demo-deployment.md` for the full guide. Summary:
- **Containerization:** `infra/docker/{backend,frontend}/Dockerfile` — multi-stage, non-root `production` targets with `HEALTHCHECK`; `docker-compose.prod.yml` additionally sets `read_only: true` + `tmpfs` for both.
- **Orchestration:** `docker-compose` only — no Kubernetes/managed-platform target chosen, since §2 of `docs/production-demo-deployment.md`'s free-tier analysis found no genuinely-free 24/7 managed platform (they all sleep on their free tier); the recommendation is either a self-hosted Oracle Cloud Always-Free VM running this same `docker-compose.prod.yml`, or a small paid always-on host.
- **Data store:** real PostgreSQL/TimescaleDB required outside `development`/`test` (enforced by startup validation). Connection pooling/retry: `app/db/base.py`.
- **No separate worker process to deploy** — the only continuously-running background work today is the in-process heartbeat loop (`app/ops/`); no Decision Pipeline/autonomous bot exists yet (`DECISIONS.md` ADR-032).
- **Secrets:** via the platform's secrets manager / `.env` file (git-ignored), never baked into images.

## 5. Backup & Recovery (Implemented and drilled against real PostgreSQL this session)

`scripts/backup_db.sh` / `scripts/restore_db.sh` — portable `pg_dump`/`pg_restore` wrappers with retention pruning. **Actually run end-to-end this session** (backup → simulated data loss → restore → integrity check) against a real local PostgreSQL 16 instance — see `docs/production-demo-deployment.md` §7 for the exact commands and result. Whichever hosting platform is chosen, prefer its own managed automated-backup feature if it has one (see §2's provider table — only the managed-Postgres options do); these scripts exist specifically to cover the free-tier/self-hosted case that doesn't.

## 6. Rollback Procedure

Every deploy is tied to a specific commit (`/health/version`'s `git_commit`) — rollback means redeploying the previous image tag. Every migration in this repo (`0001`–`0004`) has a tested `downgrade()`, verified this session against real PostgreSQL, not just sqlite. Full reasoning: `docs/disaster-recovery.md` "What happens if deployment rolls back?".

## 7. Monitoring in Production-Demo (Implemented — see `docs/operations-runbook.md`)

- Health/readiness probes: `/api/v1/health` (liveness), `/api/v1/health/ready` (dependency checks + `ready_for_trading`), `/api/v1/health/detailed` (heartbeat/watchdog/market-data/alerts), `/api/v1/health/version`.
- Alerting: `app/ops/alerts.py::AlertService` — dashboard-logged + DB-persisted always; optional Telegram/Discord webhook if configured.
- **Not yet implemented:** `/metrics` (Prometheus) and Grafana dashboards remain `ROADMAP.md` Phase 16 scope — `app/ops/`'s health/heartbeat endpoints cover today's monitoring needs without a metrics-scraping stack.

## 8. Live Trading Deployment Gate

Per `ROADMAP.md` Phase 17, no environment is permitted to enable real-funds Live trading until: dependency/secrets scanning is clean (not just advisory — see `CLAUDE.md` §9 for today's status), a security review pass has occurred, encryption-at-rest for exchange credentials is verified in that environment, and the kill switch has been tested end-to-end in that environment specifically. This gate is unaffected by the external-labeled "Phase 12" production-infrastructure work described above — that work is DEMO-only and does not advance Live-trading readiness (`DECISIONS.md` ADR-032).

## 9. Status

Local dev (docker-compose and bare venv/npm) and CI are fully implemented and verified. Production-demo deployment architecture (Docker hardening, backup/restore, health/heartbeat/watchdog/alerting, fail-fast config validation) is implemented and verified as far as the sandbox that built it allowed — real PostgreSQL (not just sqlite), a real backup/restore drill, and `docker compose config` validation all passed there. Not yet done: an actual deployment to any hosting provider (no credentials available to any session so far — this is the one item genuinely blocking calling this phase complete), a local `docker build`/`docker compose up` in *this* session's sandbox (no daemon here; CI's own job does build for real), and TimescaleDB-extension-specific verification (plain PostgreSQL 16 was available on the branch that verified this, not TimescaleDB). See `docs/production-demo-deployment.md` §9 for the complete accounting.

**Autonomous Demo Trading Orchestrator (`ROADMAP.md` Phase 10):** runs as background `asyncio` tasks inside the existing FastAPI/`uvicorn` process — no new Docker service or worker process is required to run a bot. This also means bots do not survive a process restart (demo account state itself, being DB-backed, is unaffected), and a bot's decision-evaluation work shares the same event loop as the API server's own request handling — mitigated by conservative default poll intervals (minimum 5s) and every pipeline call being genuinely `async`. See `docs/autonomous-demo.md` §13 for the full discussion, including why moving this to a dedicated worker (Celery/Arq — still an open `DECISIONS.md` question) would be the natural next step for a production deployment running many bots/sessions.

**Forward Testing (`ROADMAP.md` Phase 11):** same in-process `asyncio`-task deployment model as the orchestrator — no new Docker service required. Unlike the orchestrator's bots, a forward-test session's state (config snapshot, decision journal, reconciliation/metrics history) is fully DB-backed and its in-process loops are **automatically reattached on the next process startup** by `app/forward_testing/recovery.py` (wired into `app/main.py`'s lifespan) for any session that was `RUNNING`/`PAUSED` when the process last stopped — this is the one deployment-relevant improvement over the orchestrator's own bots, not a change to the underlying single-process model. A rolling/zero-downtime deploy still needs the same care this document's §4 already calls for background workers ("drain gracefully before restart") — a forward-test session's background loops are cancelled (not gracefully drained mid-decision) on process shutdown today; the next startup's recovery reattaches them rather than losing the session, but an in-flight decision evaluation at the exact moment of shutdown is simply retried on the next poll cycle rather than completed. See `docs/forward-testing.md` §2/§4.

**Production ops layer (`app/ops/`, merged onto this trunk — `DECISIONS.md` ADR-039/ADR-041):** the heartbeat/watchdog described in §7 above currently supervises only its own heartbeat loop, not `TradingOrchestrator`'s or `ForwardTestRunner`'s background tasks — extending watchdog supervision to those loops is follow-up work, not yet done.
