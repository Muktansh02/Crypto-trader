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

## 2. Local Development (Target — Phase 1)

- `docker-compose.yml` at repo root brings up: `api` (FastAPI, hot-reload), `frontend` (Next.js dev server), `postgres` (with TimescaleDB extension), `redis`, and optionally `minio` (S3-compatible object storage for model artifacts).
- Configuration via `.env` (gitignored), seeded from `.env.example`.
- `docker-compose up` should be sufficient to reach a working stack; migrations run automatically on API startup in dev (Alembic), or via an explicit `make migrate` target — exact mechanism to be finalized in Phase 1 and documented here.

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

**Partially implemented.** `backend/Dockerfile` and root `docker-compose.yml` (api + postgres/timescaledb + redis, migrations run automatically via `alembic upgrade head` on container start per §2) exist. `backend/.env.example` documents required configuration. **Not verified**: the Docker image build was attempted in the sandbox that produced this work and blocked by that environment's network egress policy (no route to the Docker Hub registry) — build and smoke-test in an environment with registry access before relying on it (see `SECURITY.md` §13). CI (§3) exists as `.github/workflows/backend-ci.yml` covering install/lint/format/type-check/dependency-scan/test/Docker-build, not yet run on real GitHub Actions infrastructure. Staging/production (§4–§8) remain target design — nothing provisioned. `frontend` has no service yet (`ROADMAP.md` Phase 14).
