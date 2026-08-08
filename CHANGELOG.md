# CHANGELOG.md

All notable changes to this project are recorded here, most recent first. Format loosely follows [Keep a Changelog](https://keepachangelog.com/); dates are in `YYYY-MM-DD`.

## [Unreleased]

### Added — 2026-08-08
- **Risk, Position Sizing & Capital Management Engine** (`backend/app/{domain/risk.py,risk,api/v1/risk_router.py}`), a standalone, DB/exchange-independent module built on top of the existing Strategy & Signal Intelligence Engine's `Signal`/`PositionState` models:
  - `app/domain/risk.py`: `RiskDecision` (structurally cannot approve more than requested), `RiskStatus`/`TriggeredRule`/`CircuitBreakerType`, `CircuitBreakerState`/`Event`, `EmergencyStopEvent`, `RiskConfigChangeEvent`, `CapitalSnapshot`, `ExposureSnapshot`.
  - `app/risk/config.py`: versioned, validated `RiskConfiguration` with hard platform ceilings that bound every profile including AGGRESSIVE; `conservative`/`balanced`/`aggressive`/`default_safe` factories; `LIVE_TRADING_ENABLED=False`/`DEMO_ONLY=True` constants.
  - `app/risk/context.py`: `RiskDecisionContext` — the Decision Context input, reusing existing Strategy Engine models rather than duplicating them.
  - `app/risk/position_sizing.py`: fixed-capital/%, risk-per-trade, ATR-based, volatility-/confidence-/liquidity-adjusted sizing methods; `select_position_size` always picks the safest (minimum) valid candidate.
  - `app/risk/state.py`: thread-safe `CapitalLedger` (atomic, race-free reservation), tz-aware daily/weekly `LossLimitTracker`, `DrawdownTracker` (manual-reset recovery), `OrderFrequencyTracker`, `CooldownTracker`, `LossStreakTracker`, `CircuitBreakerRegistry` (all 9 breaker types), `EmergencyStopController`, `KillSwitch` (env-forceable, default off), `PositionTracker`.
  - `app/risk/rules.py`: pure gate checks — data quality/staleness, spot-only short protection, stop-loss/take-profit/risk-reward validation, spread/slippage/volatility/liquidity, evidence- and regime-based risk multipliers (never unlimited from high confidence).
  - `app/risk/pipeline.py`: `RiskEngine.evaluate()` — the full ordered, non-bypassable gate, atomic under one lock so concurrent evaluations cannot double-spend capital; administrative controls (config revision, emergency stop, kill switch, drawdown reset) and Execution Engine bookkeeping hooks (`update_equity`, `record_exit`).
  - `app/risk/audit.py`: in-memory, bounded, append-only `RiskEventLog`.
  - `app/risk/security_guard.py`: import-boundary reuse + credential-field blocklist backing the CRITICAL SECURITY TESTS.
  - `app/api/v1/risk_router.py` + `risk_schemas.py`: unauthenticated, in-process FastAPI endpoints for config/profile, evaluate, exposure, circuit breakers, emergency stop, kill switch, and audit-log/rejected-trade endpoints; wired into `app/main.py` alongside the existing Strategy Engine router.
  - `backend/tests/`: 124 new tests (unit/integration/security) — every `RiskConfiguration` validation branch and hard ceiling, every sizing method, every state tracker, every pipeline rule/branch, real-thread concurrency tests proving atomic capital reservation, the API layer, backtest integration with the existing Strategy Engine, and the CRITICAL tests named explicitly in the task spec (capital safety incl. concurrency, drawdown, daily loss, stop-loss-required, live-safety). **246 tests total** across both standalone engines; `ruff`, `black`, `isort`, `mypy --strict` all clean.
  - New doc: `docs/risk-engine.md` — architecture, design rationale, and known limitations.
- Documentation updates reflecting the above: `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md` §10, `RISK_ENGINE.md`, `DATABASE.md` §3, `API_REFERENCE.md` §6, `TESTING.md` §5/§8, `SECURITY.md` §11b, `TASKS.md`, `ROADMAP.md` Phase 5, `DECISIONS.md` (ADR-010).

### Notes — 2026-08-08
- This module was built under a task-supplied label of "Phase 9," which does **not** match this repository's own `ROADMAP.md`/`TASKS.md` phase numbering (Phase 5 = Risk Engine there; Phase 9 = AI Advisory Layer). See `docs/risk-engine.md` §0 and `DECISIONS.md` ADR-010 for the full accounting. It does **not** satisfy `ROADMAP.md` Phases 1–3, 6, 8, 9 (the real AI Advisory Layer), 10–13 — those remain fully pending. No database, authentication, real Portfolio Service, or Execution Engine wiring was added. Live trading remains categorically disabled (`LIVE_TRADING_ENABLED=False`, `DEMO_ONLY=True`).

### Added — 2026-08-07 (2)
- **Strategy & Signal Intelligence Engine** (`backend/app/{domain,strategies,api}`), a standalone, DB/exchange-independent module:
  - `app/domain/`: `Candle`/`Timeframe`/`MarketDataWindow` (look-ahead-safe by construction), `Signal`/`SignalAction`/`SignalStrength`/`MarketRegime`, read-only `PositionState`.
  - `app/strategies/features/`: causal indicator library (SMA/EMA/RSI/MACD/ATR/Bollinger Bands/ADX/ROC/Momentum/VWAP, all with explicit `NOT_READY`/warm-up handling), a deterministic feature pipeline + Data Quality Gate, and leakage-safe fit-once normalizers.
  - `app/strategies/regime.py`: deterministic market-regime classifier (`TRENDING_UP`/`TRENDING_DOWN`/`SIDEWAYS`/`HIGH_VOLATILITY`/`LOW_VOLATILITY`/`UNKNOWN`).
  - `app/strategies/base.py` + `registry.py`: `IStrategy` interface, `ParameterSpec`/`StrategyConfig` (typed, versioned, validated), strategy registry.
  - 5 reference strategies: trend-following, momentum, mean-reversion (explicitly refuses unsuitable regimes), breakout (no self-referential range), DCA/scheduled-entry (makes no profitability claim).
  - `app/strategies/ensemble.py`: multi-method signal aggregator (majority/weighted/confidence-weighted/regime-selected/strategy-ranking), defaults to `HOLD` on unresolved conflict — never a blind average.
  - `app/strategies/filters.py`: signal filter chain (data quality, regime compatibility, confidence, reward/risk, liquidity, volatility, cooldown, fingerprint dedup, position awareness).
  - `app/strategies/backtest.py` + `metrics.py`: scope-limited, no-look-ahead, transaction-cost-aware backtest runner; return/win-rate/profit-factor/drawdown/Sharpe/Sortino/expectancy metrics with regime-segmented breakdown and buy-and-hold/cash benchmarks.
  - `app/strategies/security_guard.py`: static import-boundary enforcement backing the CRITICAL SAFETY TEST (strategies cannot reach execution/persistence/exchange/credentials).
  - `app/api/v1/`: unauthenticated, in-process FastAPI endpoints for strategies/signals/regimes/backtests.
  - `backend/tests/`: 122 tests (unit/integration/security) covering indicators, feature pipeline, regime detection, all 5 strategies, ensemble conflict resolution, filters, look-ahead/leakage detection, warm-up handling, position awareness, config versioning, timeframe alignment, determinism/reproducibility, the full pipeline end-to-end, backtest integration, the API layer, and the safety boundary. `ruff`, `black`, `isort`, `mypy --strict` all clean.
  - New doc: `docs/strategy-engine.md` — architecture, design rationale, and known limitations.
- Documentation updates reflecting the above: `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md` §7, `API_REFERENCE.md` §5, `DATABASE.md` §3, `TESTING.md` §5/§8, `SECURITY.md` §11a, `TASKS.md`, `ROADMAP.md`, `DECISIONS.md` (ADR-009).

### Notes — 2026-08-07 (2)
- This module was built under a task-supplied label of "Phase 6," which does **not** match this repository's own `ROADMAP.md`/`TASKS.md` phase numbering (Phase 4 = Strategy Engine there). See `docs/strategy-engine.md` §0 and `DECISIONS.md` ADR-009 for the full accounting. It does **not** satisfy `ROADMAP.md` Phases 1–3, 5, 6, 7, 10, 12, or 13 — those remain fully pending. No database, exchange integration, authentication, or frontend was added.

### Added — 2026-08-07
- Initial project planning and full documentation suite establishing the architecture for the AI Algorithmic Crypto Trading Platform, before any application code was written:
  - `CLAUDE.md` — operating manual for future development sessions.
  - `PROJECT_CONTEXT.md` — living status snapshot.
  - `ARCHITECTURE.md` — full system design (exchange-agnostic adapter layer, multi-source Decision Pipeline, non-bypassable Risk Engine, shared Backtest/Forward-Test/Live execution pipeline).
  - `TASKS.md` — granular, phase-organized task tracker.
  - `ROADMAP.md` — 19-phase delivery plan with objectives, deliverables, dependencies, acceptance criteria, and effort estimates.
  - `DECISIONS.md` — architecture decision records (exchange abstraction, decision pipeline authority model, Claude advisory-only role, shared backtest/live pipeline, tech stack choices).
  - `RISK_ENGINE.md` — risk engine specification (position sizing, exposure limits, circuit breakers, kill switch).
  - `DATABASE.md` — target schema (PostgreSQL + TimescaleDB) covering users/accounts, strategies, orders/trades/positions, decision audit log, forecasts, advisory opinions.
  - `API_REFERENCE.md` — planned endpoint catalog and API conventions.
  - `DEPLOYMENT.md` — target dev/staging/production deployment architecture.
  - `TESTING.md` — testing strategy and standards.
  - `SECURITY.md` — security policy, threat model, and controls.
  - `CONTRIBUTING.md` — contribution process and definition of done.
  - `README.md` — project overview and documentation map.

### Notes
- This release contains **documentation and architecture only** — no application code, infrastructure, or database exists yet.
- Next milestone: Phase 1 — Foundations (see `ROADMAP.md`), to begin only when explicitly instructed.
