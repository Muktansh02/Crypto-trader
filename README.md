# AI Algorithmic Crypto Trading Platform

An enterprise-grade platform for AI-assisted algorithmic cryptocurrency trading — combining technical indicators, pre-trained forecasting models, deterministic strategies, a mandatory risk engine, and optional Claude-based advisory analysis into a single auditable decision pipeline.

> **Project status: Planning & Architecture (Phase 0) complete. A standalone Strategy & Signal Intelligence Engine exists under `backend/` (see `docs/strategy-engine.md`) — indicators, feature pipeline, regime detection, 5 reference strategies, signal ensemble, and a scope-limited backtester, fully tested.** It has no database, exchange integration, auth, or frontend. `ROADMAP.md` Phases 1–3, 5, 6, 7, and 8 onward are still fully pending. See `PROJECT_CONTEXT.md` for the live status snapshot.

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

## Tech Stack (Planned)

- **Backend:** Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic
- **Frontend:** React, Next.js, TypeScript, TailwindCSS
- **Data:** PostgreSQL 16 + TimescaleDB, Redis 7
- **ML:** PyTorch / scikit-learn for forecasting models
- **AI Advisory:** Anthropic Claude API (optional, advisory-only)
- **Infra:** Docker, Kubernetes (production target), GitHub Actions CI/CD

Full rationale for each choice is recorded in `DECISIONS.md`.

## Getting Started

There is no running application yet (no API server with auth/DB, no frontend, no `docker-compose up`) — that arrives with Phase 1 (Foundations). What you *can* run today is the standalone Strategy & Signal Intelligence Engine's test suite and its in-process API (see `docs/strategy-engine.md` §13, `TESTING.md` §5):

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
