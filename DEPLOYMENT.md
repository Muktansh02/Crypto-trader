# DEPLOYMENT.md — Deployment Guide

Status: **local dev + CI implemented, staging/production not provisioned.** `ROADMAP.md` Phase 1 Stage A (scaffold) delivered the `docker-compose` dev stack and GitHub Actions CI described in §2/§3 below — those sections are no longer aspirational. Staging/production (§4 onward) remain target design until Phase 18.

---

## 1. Environments

| Environment | Purpose | Infra |
|---|---|---|
| Local Dev | Individual development | `docker-compose` on a developer machine |
| CI | Automated test/build on every PR | GitHub Actions ephemeral runners |
| Staging | Pre-production validation, forward-testing against real market data with no real funds | Same topology as production, smaller scale |
| Production | Live platform, may include real-funds Live trading once Phase 12+ is complete and audited | Containers on Kubernetes or a managed platform (target chosen per `DECISIONS.md` open question) |

## 2. Local Development (Implemented — Phase 1 Stage A)

- `docker-compose.yml` at repo root brings up: `api` (FastAPI, hot-reload via `uvicorn --reload`), `frontend` (Next.js dev server), `postgres` (`timescale/timescaledb` image), `redis`. No `minio` yet — deferred until Phase 8 (Forecasting) actually needs model-artifact storage, to avoid an unused service in the dev stack.
- Dockerfiles (`infra/docker/backend/Dockerfile`, `infra/docker/frontend/Dockerfile`) are multi-stage with `development`/`production` targets — see `DECISIONS.md` ADR-009. `docker-compose.yml` uses the `development` target; `docker-compose.prod.yml` is an overlay that switches to `production` (`docker compose -f docker-compose.yml -f docker-compose.prod.yml up`).
- Configuration via `backend/.env` / `frontend/.env.local` (gitignored), seeded from the `.env.example` in each app directory. `scripts/bootstrap.sh` automates first-time setup (venv + `uv pip install`, `npm install`, copying `.env.example` files).
- `docker compose up` brings up the full stack. No Alembic migrations exist yet (no tables — see `DATABASE.md`), so there is nothing to auto-run on startup yet; that lands with Phase 1 Stage B.
- Backend dependency management: `uv` + a standard `pyproject.toml` (`DECISIONS.md` ADR-011), not `poetry`.

## 3. CI Pipeline (Implemented — Phase 1 Stage A)

`.github/workflows/ci.yml`, triggered on pull requests and pushes to `main`:
1. **backend-lint** — `uv` install, `ruff check`, `black --check`, `isort --check-only`, `mypy --strict`.
2. **backend-test** — `pytest` (with coverage) against ephemeral Postgres (`timescale/timescaledb`) + Redis service containers.
3. **frontend-lint** — `eslint`, `tsc --noEmit`, `prettier --check`.
4. **frontend-test** — `vitest run --coverage`.
5. **frontend-build** — `next build`.
6. **docker-build** — builds both `production`-target images (`docker/build-push-action`, GHA layer caching) and validates `docker compose config` for both the base and prod-overlay compose files, after all the above jobs pass.
7. Dependency + secrets scanning are **not yet wired** (tracked for Phase 17, per the original plan) — do not assume CI catches vulnerable dependencies or leaked secrets today.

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

Local dev (`docker compose up`) and CI (§2, §3) are implemented and verified as of Phase 1 Stage A. `/api/v1/health` and `/api/v1/health/ready` are live (readiness checks Postgres + Redis connectivity, degrading gracefully if either is unreachable). Everything from §4 onward (staging/production, backup/recovery, rollback, Prometheus/Grafana, the Live Trading gate) remains target design — none of it is provisioned. Treat §4–§8 as not executable today.
