# AI Algorithmic Crypto Trading Platform

An enterprise-grade platform for AI-assisted algorithmic cryptocurrency trading — combining technical indicators, pre-trained forecasting models, deterministic strategies, a mandatory risk engine, and optional Claude-based advisory analysis into a single auditable decision pipeline.

> **Project status: Authentication, User Management, and the Secure API Credential Vault are implemented** (backend only — see `PROJECT_CONTEXT.md` for the live status snapshot). Exchange integration (CoinDCX), trading logic, and the frontend do not exist yet.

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

## Tech Stack (Planned)

- **Backend:** Python 3.12+, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic
- **Frontend:** React, Next.js, TypeScript, TailwindCSS
- **Data:** PostgreSQL 16 + TimescaleDB, Redis 7
- **ML:** PyTorch / scikit-learn for forecasting models
- **AI Advisory:** Anthropic Claude API (optional, advisory-only)
- **Infra:** Docker, Kubernetes (production target), GitHub Actions CI/CD

Full rationale for each choice is recorded in `DECISIONS.md`.

## Getting Started

Backend only — no frontend exists yet.

```
cd backend
uv venv --python 3.12 .venv && source .venv/bin/activate
uv pip install -e ".[dev]"
cp .env.example .env   # fill in JWT_SECRET_KEY and VAULT_MASTER_KEY, see comments in the file
# Bring up Postgres + Redis (docker-compose up -d postgres redis, or local services), then:
alembic upgrade head
uvicorn app.main:app --reload
# API docs: http://localhost:8000/api/docs
```

Or via Docker: `docker-compose up` from the repo root (builds the API image, starts Postgres/TimescaleDB + Redis, runs migrations on startup). Note: the Docker build was not verified end-to-end in the sandbox that produced this phase — see `SECURITY.md` §13.

Run tests: `cd backend && pytest` (see `TESTING.md` §5).

## Project Governance

This is a long-term, production-grade project. Contributions favor clean, modular, maintainable architecture over speed; every feature ships with logging, tests, and documentation. See `CONTRIBUTING.md` for the full process and `CLAUDE.md` for the standing rules every session must follow.

## License

Not yet determined.
