# AI Algorithmic Crypto Trading Platform

An enterprise-grade platform for AI-assisted algorithmic cryptocurrency trading — combining technical indicators, pre-trained forecasting models, deterministic strategies, a mandatory risk engine, and optional Claude-based advisory analysis into a single auditable decision pipeline.

> **Project status: Planning & Architecture (Phase 0) complete. Two standalone modules exist under `backend/`: a Strategy & Signal Intelligence Engine (see `docs/strategy-engine.md`) — indicators, feature pipeline, regime detection, 5 reference strategies, signal ensemble, and a scope-limited backtester — and an AI Advisory / LLM Market Intelligence Engine (see `docs/llm-architecture.md`) — structured evidence packets, a provider-agnostic LLM abstraction, versioned/injection-defended prompts, decision validation, cost/budget/rate control, and an audit trail. Both are fully tested (263 backend tests total).** Neither has a database, exchange integration, auth, or frontend. `ROADMAP.md` Phases 1–3, 5, 6, 7, 8, and 10 onward are still fully pending. See `PROJECT_CONTEXT.md` for the live status snapshot.

---

## What This Is

This is **not** a simple trading bot. It is a decision-support and execution platform where no single signal — including a single LLM response — is ever allowed to trigger a trade on its own. Every trade decision is formed by combining multiple independent sources and passes through a non-bypassable risk gate before execution. See `ARCHITECTURE.md` for the full design.

Core capabilities (planned, see `ROADMAP.md` for delivery order):
- **Demo Trading** — simulated trading against live market data.
- **Live Trading** — real execution via CoinDCX, gated behind extensive validation.
- **AI-Assisted Decision Support** — optional Claude advisory analysis as one weighted input, never the sole decision-maker.
- **Historical Backtesting** — replay strategies against historical data through the same pipeline used live.
- **Forward Testing** — continuous, unattended paper-trading validation before a strategy is Live-eligible.
- **Strategy Management** — pluggable, versioned, configuration-driven strategies.
- **Portfolio Management** — positions, balances, PnL, reconciliation.
- **Risk Management** — position sizing, exposure limits, circuit breakers, kill switch.
- **Analytics** — Sharpe/Sortino, drawdown, win rate, and more, computed identically across Backtest/Forward-Test/Live.

## Supported Exchanges

**CoinDCX** only, initially. The architecture is exchange-agnostic by design (see `ARCHITECTURE.md` §5 and `DECISIONS.md` ADR-005) — adding a new exchange requires implementing one adapter interface, never changing core trading logic.

## Documentation Map

| Document | Purpose |
|---|---|
| `CLAUDE.md` | Operating manual for AI/human contributors — read this first |
| `PROJECT_CONTEXT.md` | Current status snapshot — read this second |
| `TASKS.md` | Granular task tracker |
| `ARCHITECTURE.md` | Full system design |
| `ROADMAP.md` | Phased delivery plan with acceptance criteria |
| `DECISIONS.md` | Architecture decision records |
| `RISK_ENGINE.md` | Risk engine specification |
| `DATABASE.md` | Schema design |
| `API_REFERENCE.md` | Endpoint catalog |
| `DEPLOYMENT.md` | Environments and infrastructure |
| `TESTING.md` | Testing strategy and standards |
| `SECURITY.md` | Security controls and threat model |
| `CONTRIBUTING.md` | Contribution process and definition of done |
| `CHANGELOG.md` | Chronological record of changes |
| `docs/strategy-engine.md` | Strategy & Signal Intelligence Engine — architecture, design rationale, known limitations |
| `docs/llm-architecture.md` | AI Advisory / LLM Market Intelligence Engine — architecture, design rationale, known limitations |
| `docs/llm-model-selection.md` | LLM provider/model research and selection rationale |

## Tech Stack (Planned)

- **Backend:** Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic
- **Frontend:** React, Next.js, TypeScript, TailwindCSS
- **Data:** PostgreSQL 16 + TimescaleDB, Redis 7
- **ML:** PyTorch / scikit-learn for forecasting models
- **AI Advisory:** Anthropic Claude API (optional, advisory-only)
- **Infra:** Docker, Kubernetes (production target), GitHub Actions CI/CD

Full rationale for each choice is recorded in `DECISIONS.md`.

## Getting Started

There is no running application yet (no API server with auth/DB, no frontend, no `docker-compose up`) — that arrives with Phase 1 (Foundations). What you *can* run today is the standalone Strategy & Signal Intelligence Engine's and AI Advisory / LLM Market Intelligence Engine's test suites and in-process APIs (see `docs/strategy-engine.md` §13, `docs/llm-architecture.md` §14, `TESTING.md` §5):

```
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
```

Start by reading `CLAUDE.md`.

## Project Governance

This is a long-term, production-grade project. Contributions favor clean, modular, maintainable architecture over speed; every feature ships with logging, tests, and documentation. See `CONTRIBUTING.md` for the full process and `CLAUDE.md` for the standing rules every session must follow.

## License

Not yet determined.
