# DEPLOYMENT.md — Deployment Guide

Status: **planned only** — no environments are provisioned yet. This document defines the target deployment architecture; it will be updated with real runbooks, commands, and verified steps as `ROADMAP.md` Phase 1 (dev) and Phase 18 (production) are implemented.

---

## 1. Environments

| Environment | Purpose | Infra |
|---|---|---|
| Local Dev | Individual development | `docker-compose` on a developer machine |
| CI | Automated test/build on every PR | GitHub Actions ephemeral runners |
| Staging | Pre-production validation, forward-testing against real market data with no real funds | Same topology as production, smaller scale |
| Production | Live platform, may include real-funds Live trading once Phase 12+ is complete and audited | Containers on Kubernetes or a managed platform (target chosen per `DECISIONS.md` open question) |

## 2. Local Development

**Target (not yet built):** `docker-compose.yml` at repo root bringing up `api`, `frontend`, `postgres` (+TimescaleDB), `redis`, optionally `minio` — this remains Phase 1 (Foundations) scope and does not exist yet.

**Actual, verified this session (no docker-compose yet):**

```bash
# Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export DATABASE_URL="sqlite+aiosqlite:///./dev.db"      # or a real postgresql+asyncpg:// URL
export JWT_SECRET_KEY="<generate a real secret>"
export CREDENTIAL_VAULT_MASTER_KEY=$(python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
export CORS_ALLOWED_ORIGINS="http://localhost:3000"      # match the frontend's actual origin
uvicorn app.main:app --reload --port 8000
# Schema auto-creates on startup outside ENVIRONMENT=production (DECISIONS.md ADR-010).
# For a real Postgres target, run `alembic upgrade head` instead of relying on auto-create.

# Frontend
cd frontend
npm install
cp .env.example .env.local   # set NEXT_PUBLIC_API_BASE_URL if not http://localhost:8000/api/v1
npm run dev
```

No Redis is required to boot the API — `RedisCache` (`app/services/cache.py`) fails soft (logs a warning, returns `None`) if Redis is unreachable, since it's a hot-cache only, never a system of record. A real Redis is still needed for the hot ticker/order-book cache to actually work in a live deployment.

Migrations run automatically on API startup for any `ENVIRONMENT` other than `production` (`AUTO_CREATE_SCHEMA=true` by default) — production must run `alembic upgrade head` as an explicit deploy step; auto-create is force-disabled there regardless of the flag. See `DECISIONS.md` ADR-010.

## 3. CI Pipeline (Target — Phase 1)

GitHub Actions, triggered on pull requests and pushes to protected branches:
1. Install dependencies (backend: `pip`/`uv`/`poetry` — tool choice finalized in Phase 1; frontend: `npm`/`pnpm`).
2. Lint (`ruff`, `eslint`) + format check (`black`, `prettier`).
3. Type-check (`mypy`, `tsc --noEmit`).
4. Unit tests (backend `pytest`, frontend test runner).
5. Integration tests (against ephemeral Postgres/Redis service containers in CI).
6. Build Docker images (validate they build; push only on merge to a deploy-tracked branch).
7. Dependency + secrets scanning (Phase 1 baseline, hardened in Phase 17).

A PR cannot merge with a red pipeline.

## 4. Staging & Production (Target — Phase 18)

- **Containerization:** each backend service (API, background workers, forward-test runner) and the frontend are independently containerized and independently deployable.
- **Orchestration:** Kubernetes (or a managed container platform — see `DECISIONS.md` open question) with separate deployments per service so the stateless API tier can scale horizontally independent of background workers.
- **Data stores:** managed PostgreSQL with TimescaleDB (or self-hosted with equivalent HA/backup guarantees) and managed Redis — not hand-rolled single-instance databases in production.
- **Promotion flow:** merge to main → deploy to staging automatically → manual promotion (or automated with health-check gates) to production.
- **Secrets:** injected via the platform's secrets manager (`SECURITY.md` §2), never baked into images.
- **Zero/low-downtime deploys:** rolling deploys for the API tier; background workers (market-data ingestion, forward-test runner) drain gracefully before restart to avoid dropped ticks or interrupted forward-test evaluation windows.

## 5. Backup & Recovery (Target — Phase 18)

- Automated PostgreSQL backups (point-in-time recovery where the managed provider supports it) with a defined retention window.
- Documented, periodically-drilled restore procedure — "we have backups" is not sufficient without a tested restore.
- Object storage (model artifacts, reports) versioned/backed up per provider defaults at minimum.

## 6. Rollback Procedure (Target — Phase 18)

- Every production deploy is tied to an immutable image tag (commit SHA), enabling redeploying the previous known-good tag as a rollback.
- Database migrations are written to be backward-compatible for at least one release where feasible (additive-first), so a code rollback doesn't require an immediate matching schema rollback.
- Rollback steps will be documented as concrete commands here once the orchestration target is chosen and implemented.

## 7. Monitoring in Production (Target — Phase 16/18)

- Health/readiness probes (`/api/v1/health`, `/api/v1/health/ready`) wired into the orchestrator's liveness/readiness checks.
- Prometheus scraping `/metrics`; Grafana dashboards for API latency/error rate, order execution latency, market-data ingestion lag, and risk-engine veto rates.
- Alerting on: exchange connectivity loss, circuit-breaker trips, elevated order-rejection rate, ingestion lag beyond threshold.

## 8. Live Trading Deployment Gate

Per `ROADMAP.md` Phase 17, no environment is permitted to enable real-funds Live trading until: dependency/secrets scanning is clean, a security review pass has occurred, encryption-at-rest for exchange credentials is verified in that environment, and the kill switch has been tested end-to-end in that environment specifically (not assumed from staging).

## 9. Status

**This section predates the branch consolidation and is stale** — CI (`.github/workflows/ci.yml`), Docker (`infra/docker/`), and `docker-compose.yml`/`docker-compose.prod.yml` do exist on the trunk now (config-validated, not build-verified — no Docker daemon in this sandbox). See `PROJECT_CONTEXT.md` "Deployment Status" for the current, authoritative snapshot.

**Autonomous Demo Trading Orchestrator (`ROADMAP.md` Phase 10):** runs as background `asyncio` tasks inside the existing FastAPI/`uvicorn` process — no new Docker service or worker process is required to run a bot. This also means bots do not survive a process restart (demo account state itself, being DB-backed, is unaffected), and a bot's decision-evaluation work shares the same event loop as the API server's own request handling — mitigated by conservative default poll intervals (minimum 5s) and every pipeline call being genuinely `async`. See `docs/autonomous-demo.md` §13 for the full discussion, including why moving this to a dedicated worker (Celery/Arq — still an open `DECISIONS.md` question) would be the natural next step for a production deployment running many bots/sessions.

**Forward Testing (`ROADMAP.md` Phase 11, this session):** same in-process `asyncio`-task deployment model as the orchestrator — no new Docker service required. Unlike the orchestrator's bots, a forward-test session's state (config snapshot, decision journal, reconciliation/metrics history) is fully DB-backed and its in-process loops are **automatically reattached on the next process startup** by `app/forward_testing/recovery.py` (wired into `app/main.py`'s lifespan) for any session that was `RUNNING`/`PAUSED` when the process last stopped — this is the one deployment-relevant improvement over the orchestrator's own bots, not a change to the underlying single-process model. A rolling/zero-downtime deploy still needs the same care this document's §4 already calls for background workers ("drain gracefully before restart") — a forward-test session's background loops are cancelled (not gracefully drained mid-decision) on process shutdown today; the next startup's recovery reattaches them rather than losing the session, but an in-flight decision evaluation at the exact moment of shutdown is simply retried on the next poll cycle rather than completed. See `docs/forward-testing.md` §2/§4.
