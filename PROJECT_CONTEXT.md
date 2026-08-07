# PROJECT_CONTEXT.md — Current Snapshot

This file is a living status snapshot. Update it at the end of every work session so the next session (Claude or human) can resume without re-deriving context. For narrative history of decisions, see `DECISIONS.md`; for the phase plan, see `ROADMAP.md`; for granular tasks, see `TASKS.md`.

**Last updated:** 2026-08-07
**Updated by:** Planning session (Claude)

---

## Current Architecture

Full detail in `ARCHITECTURE.md`. Summary: Python/FastAPI backend, React/Next.js/TypeScript frontend, PostgreSQL + TimescaleDB, Redis. Exchange-agnostic core via an `IExchangeAdapter` interface, with CoinDCX as the first implementation. All trade decisions pass through a single Decision Pipeline (technical indicators + forecasting models + deterministic strategies + optional Claude advisory) gated by a mandatory Risk Engine before reaching the Execution Engine. Backtesting, Forward Testing, and Live Trading share the same pipeline and differ only in the execution adapter (simulated vs. real).

## Completed Work

- Project planning and full documentation suite: `CLAUDE.md`, `PROJECT_CONTEXT.md` (this file), `ARCHITECTURE.md`, `TASKS.md`, `CHANGELOG.md`, `README.md`, `DECISIONS.md`, `ROADMAP.md`, `SECURITY.md`, `RISK_ENGINE.md`, `API_REFERENCE.md`, `DATABASE.md`, `DEPLOYMENT.md`, `TESTING.md`, `CONTRIBUTING.md`.
- No application code, infrastructure, or database exists yet — this was a planning-only engagement (see task instructions in project history).

## Pending Work

Everything in `ROADMAP.md` Phases 1–19. Nothing has started. The immediate next step, when instructed, is **Phase 1: Foundations**.

## Next Milestone

**Phase 1 — Foundations.** Objectives: repository scaffolding matching `CLAUDE.md` §6 folder structure, CI/CD skeleton (lint/type-check/test on PR), configuration and secrets management, base database schema + migrations tooling, authentication skeleton (JWT, RBAC roles). See `ROADMAP.md` for full acceptance criteria.

## Database Status

Not created. Schema is **designed** in `DATABASE.md` (entities, relationships, TimescaleDB usage plan) but no migrations, no running database, no ORM models exist yet.

## API Status

Not created. Endpoint catalog structure defined in `API_REFERENCE.md`; no endpoints implemented.

## Deployment Status

Not created. Target dev (`docker-compose`) and production (containers on Kubernetes or managed platform) environments are specified in `DEPLOYMENT.md`; nothing has been provisioned.

## Testing Status

Not created. Testing strategy, tooling, and coverage expectations defined in `TESTING.md`; no test suite exists yet since no code exists.

## Current Blockers

None technical — this is a clean start. Open decisions that should be resolved before/at the start of the phase that needs them (tracked in `DECISIONS.md` "Open Questions"):
- Background job framework: Celery vs Arq.
- Model registry approach for the Forecasting Engine.
- Exact signal-aggregation weighting formula for the Decision Pipeline.
- Frontend state-management library.
- Production container orchestration target.

## How to Resume

1. Read `CLAUDE.md`, then this file, then `TASKS.md`.
2. Confirm scope with the user before starting Phase 1 implementation — the current instruction set was explicitly planning-only ("Do NOT write the application").
3. Follow the git workflow in `CONTRIBUTING.md` / `CLAUDE.md` §7 for every subsequent change.
