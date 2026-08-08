# PROJECT_CONTEXT.md — Current Snapshot

This file is a living status snapshot. Update it at the end of every work session so the next session (Claude or human) can resume without re-deriving context. For narrative history of decisions, see `DECISIONS.md`; for the phase plan, see `ROADMAP.md`; for granular tasks, see `TASKS.md`.

**Last updated:** 2026-08-08
**Updated by:** AI Advisory / LLM Market Intelligence Engine session (Claude)

---

## Current Architecture

Full detail in `ARCHITECTURE.md`. Summary: Python/FastAPI backend, React/Next.js/TypeScript frontend, PostgreSQL + TimescaleDB, Redis. Exchange-agnostic core via an `IExchangeAdapter` interface, with CoinDCX as the first implementation. All trade decisions pass through a single Decision Pipeline (technical indicators + forecasting models + deterministic strategies + optional Claude advisory) gated by a mandatory Risk Engine before reaching the Execution Engine. Backtesting, Forward Testing, and Live Trading share the same pipeline and differ only in the execution adapter (simulated vs. real).

## Completed Work

- Project planning and full documentation suite (Phase 0): `CLAUDE.md`, `PROJECT_CONTEXT.md` (this file), `ARCHITECTURE.md`, `TASKS.md`, `CHANGELOG.md`, `README.md`, `DECISIONS.md`, `ROADMAP.md`, `SECURITY.md`, `RISK_ENGINE.md`, `API_REFERENCE.md`, `DATABASE.md`, `DEPLOYMENT.md`, `TESTING.md`, `CONTRIBUTING.md`.
- **Strategy & Signal Intelligence Engine** (`backend/app/{domain,strategies,api}`) — a standalone, DB/exchange-independent module implementing: causal indicator library (SMA/EMA/RSI/MACD/ATR/Bollinger/ADX/ROC/Momentum/VWAP), a look-ahead-safe feature pipeline + data-quality gate, deterministic market-regime detection, 5 configurable reference strategies (trend-following, momentum, mean-reversion, breakout, DCA), a non-averaging signal ensemble/aggregator, a signal filter chain (confidence/RR/liquidity/volatility/cooldown/dedup/regime/position), a scope-limited no-look-ahead backtest runner with transaction costs and benchmarks, performance metrics, and an unauthenticated in-process FastAPI layer. 122 tests (unit/integration/security), all passing; `ruff`, `black`, and `mypy --strict` all clean. **Full detail and known limitations: `docs/strategy-engine.md`.**
  - **Important:** this module was built under a task-supplied label of "Phase 6," which does **not** match this repo's own `ROADMAP.md` numbering (see `docs/strategy-engine.md` §0 and `DECISIONS.md` ADR-009). It functionally corresponds to `ROADMAP.md` Phase 4 plus narrow slices of Phases 7/10/13 — it does **not** satisfy Phases 1–3, 5, 7, 10, 12, or 13, all of which remain fully pending.
- **AI Advisory / LLM Market Intelligence Engine** (`backend/app/ai_advisory`, `backend/app/api/v1/ai_router.py`) — a standalone, DB/exchange-independent module implementing: a standardized `DecisionEvidence` packet (reusing real Strategy Engine `Signal`/`MarketRegime` output, with documented placeholders for the not-yet-built Forecast/Portfolio/Risk layers), an `LLMProvider` abstraction (`OpenRouterProvider` + offline `MockLLMProvider`), versioned prompts with prompt-injection defense, strict-schema `LLMDecisionContext` output with numeric-sanity validation and hallucination defense (`UNKNOWN` over invention), a decision cache/rate-limiter/budget guard, an event-driven trigger system (4 analysis modes, no per-tick calls), evidence-agreement/decision-quality scoring, a configurable Strategy+Forecast+LLM combination policy that never lets an LLM-only opinion trigger a trade (ADR-004), an append-only decision audit trail, post-trade analysis, and an unauthenticated in-process API — no DB, no exchange, no auth, no real market/forecast/risk/portfolio feed. 141 new tests (unit/security/prompt-injection/integration), all passing; `ruff`/`black`/`mypy --strict` all clean. **Full detail and known limitations: `docs/llm-architecture.md`.**
  - **Important:** this module was built under a task-supplied label of "Phase 8," which does **not** match this repo's own `ROADMAP.md` numbering (see `docs/llm-architecture.md` §0 and `DECISIONS.md` ADR-010). It functionally corresponds to `ROADMAP.md` Phase 9 (AI Advisory Layer), expanded well beyond that phase's original scope — it does **not** satisfy Phases 1–3, 5, 6, 7, 8, or 10, all of which remain fully pending.
- No database, exchange integration, authentication, or frontend exists yet.

## Pending Work

Everything in `ROADMAP.md` Phases 1–3, 5, 6 (real Execution/Demo), 7 (full Backtesting Engine), 8 (Forecasting Models), 9 (full AI Advisory integration), 10–19. The immediate next step, when instructed, is still **Phase 1: Foundations** — the Strategy Engine and AI Advisory work does not remove this dependency, it just gives Phase 1+ something real to plug into once built.

## Next Milestone

**Phase 1 — Foundations.** Objectives: repository scaffolding matching `CLAUDE.md` §6 folder structure (the `backend/app/{domain,strategies,api}` subset already exists and should be extended, not replaced), CI/CD skeleton (lint/type-check/test on PR — commands already proven locally, see `docs/strategy-engine.md` and `TESTING.md` §5), configuration and secrets management, base database schema + migrations tooling, authentication skeleton (JWT, RBAC roles). See `ROADMAP.md` for full acceptance criteria.

## Database Status

Not created. Schema is **designed** in `DATABASE.md` (entities, relationships, TimescaleDB usage plan) but no migrations, no running database, no ORM models exist yet. The Strategy Engine's `StrategyConfig`/`Signal`/backtest results are in-memory Pydantic/dataclass models only — DB persistence is Phase 1 work.

## API Status

Partially exercised. `API_REFERENCE.md` §5 (Strategies) and §10 (AI Advisory) are backed by real, tested endpoints today — but unauthenticated and in-memory only (`backend/app/api/v1/router.py`, `backend/app/api/v1/ai_router.py`; see `docs/strategy-engine.md` §13 and `docs/llm-architecture.md` §14). No other section of `API_REFERENCE.md` has any implementation.

## Deployment Status

Not created. Target dev (`docker-compose`) and production (containers on Kubernetes or managed platform) environments are specified in `DEPLOYMENT.md`; nothing has been provisioned.

## Testing Status

`backend/` has a real test suite: 263 tests across `tests/unit`, `tests/integration`, `tests/security` — 122 for the Strategy Engine (see `docs/strategy-engine.md`) plus 141 new tests for the AI Advisory / LLM Market Intelligence Engine (see `docs/llm-architecture.md`), including adversarial prompt-injection tests. No tests exist for anything outside these two modules since no other application code exists yet. Run via `cd backend && source .venv/bin/activate && python -m pytest -q` (see `TESTING.md` §5 for the full command set including lint/type-check).

## Current Blockers

None technical — Phases 1–3 are simply not started yet. Open decisions that should be resolved before/at the start of the phase that needs them (tracked in `DECISIONS.md` "Open Questions"):
- Background job framework: Celery vs Arq.
- Model registry approach for the Forecasting Engine.
- Exact signal-aggregation weighting formula for the (future, multi-source) Decision Pipeline — note the Strategy-Engine-only ensemble in `app/strategies/ensemble.py` and the AI-Advisory-only `DefaultDecisionPolicy` in `app/ai_advisory/policy.py` are narrower, already-decided mechanisms and do not resolve this open question.
- Frontend state-management library.
- Production container orchestration target.

## How to Resume

1. Read `CLAUDE.md`, then this file, then `TASKS.md`, then `docs/strategy-engine.md`/`docs/llm-architecture.md` if touching either standalone module.
2. Confirm scope with the user before starting Phase 1 implementation.
3. Follow the git workflow in `CONTRIBUTING.md` / `CLAUDE.md` §7 for every subsequent change.
4. Do not assume Phases 1–3 exist because `backend/app/strategies/` exists, or that Phases 5/6/8/9 exist because `backend/app/ai_advisory/` exists — they don't; see `DECISIONS.md` ADR-009 and ADR-010.
