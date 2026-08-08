# AI Algorithmic Crypto Trading Platform

An enterprise-grade platform for AI-assisted algorithmic cryptocurrency trading — combining technical indicators, pre-trained forecasting models, deterministic strategies, a mandatory risk engine, and optional Claude-based advisory analysis into a single auditable decision pipeline.

> **Project status: nine previously-fragmented phase branches consolidated onto one trunk (`DECISIONS.md` ADR-020/ADR-030/ADR-031).** Implemented and running as one app: CoinDCX exchange integration (read-only market data + credential vault), JWT auth, Demo Trading Engine + Market Replay + Backtesting, the Strategy & Signal Intelligence Engine, a pre-trained Forecasting layer, a Risk Engine, and an AI Advisory / LLM Market Intelligence Engine. **None of these are wired together into one automated flow yet** — that's the Decision Pipeline (`ROADMAP.md` Phase 10), still pending, along with RBAC/refresh-rotation auth and a real Portfolio Service. `LIVE_TRADING_ENABLED` is hard-clamped off in code at multiple layers. See `PROJECT_CONTEXT.md` for the live status snapshot.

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
| `docs/risk-engine.md` | Risk Engine (as-built) — architecture, design rationale, known limitations |
| `docs/model-selection.md` | Forecasting model research and selection rationale |
| `docs/llm-architecture.md` | AI Advisory / LLM Market Intelligence Engine — architecture, design rationale, known limitations |
| `docs/llm-model-selection.md` | LLM provider/model research and selection rationale |

## Tech Stack (Planned)

- **Backend:** Python 3.11+ (3.12+ target, see `CLAUDE.md` §4), FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic
- **Frontend:** React, Next.js, TypeScript, TailwindCSS
- **Data:** PostgreSQL 16 + TimescaleDB, Redis 7
- **ML:** PyTorch / scikit-learn for forecasting models
- **AI Advisory:** Anthropic Claude API (optional, advisory-only)
- **Infra:** Docker, Kubernetes (production target), GitHub Actions CI/CD

Full rationale for each choice is recorded in `DECISIONS.md`.

## Getting Started

`docker-compose.yml`/`docker-compose.prod.yml` exist (config-validated, not build-verified — no Docker daemon in this sandbox); the fastest way to run it locally today is directly:

```bash
# Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export DATABASE_URL="sqlite+aiosqlite:///./dev.db"
export JWT_SECRET_KEY="<generate a real secret>"
export CREDENTIAL_VAULT_MASTER_KEY=$(python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
uvicorn app.main:app --reload --port 8000

# Frontend (separate terminal)
cd frontend
npm install
npm run dev
```

See `DEPLOYMENT.md` §2 for the full verified command set, and `TESTING.md` §5 to run the test suites. Start by reading `CLAUDE.md`.

## Project Governance

This is a long-term, production-grade project. Contributions favor clean, modular, maintainable architecture over speed; every feature ships with logging, tests, and documentation. See `CONTRIBUTING.md` for the full process and `CLAUDE.md` for the standing rules every session must follow.

## License

Not yet determined.
