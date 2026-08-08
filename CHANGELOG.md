# CHANGELOG.md

All notable changes to this project are recorded here, most recent first. Format loosely follows [Keep a Changelog](https://keepachangelog.com/); dates are in `YYYY-MM-DD`.

## [Unreleased]

### Added — 2026-08-08
- **AI Advisory / LLM Market Intelligence Engine** (`backend/app/ai_advisory`, `backend/app/api/v1/ai_router.py`), a standalone, DB/exchange-independent module:
  - `app/ai_advisory/evidence.py` + `evidence_builder.py`: standardized `DecisionEvidence` packet with per-item freshness/staleness tracking and a construction-time no-look-ahead guard; reuses real Strategy Engine `Signal`/`MarketRegime` output unmodified, with explicitly documented conservative placeholders for the not-yet-built Forecast/Portfolio/Risk layers.
  - `app/ai_advisory/providers/`: `LLMProvider` protocol, `OpenRouterProvider` (isolated, key-safe OpenAI-compatible structured-output adapter), offline `MockLLMProvider` (default when no API key configured — used by the in-process API and the entire test suite, zero network/cost), optional `FallbackProvider`.
  - `app/ai_advisory/config.py`: configurable `FAST_MODEL`/`DEEP_MODEL` routing by `AnalysisMode`, budget/rate-limit/trigger thresholds, all env-driven (`LLM_*`) — no model name hardcoded outside config.
  - `app/ai_advisory/prompts.py` + `schema.py`: versioned prompts (`decision-analysis-v1`, `post-trade-analysis-v1`) with system/evidence/task/schema separation and explicit prompt-injection defense; strict JSON Schema for structured output.
  - `app/ai_advisory/decision.py` + `validator.py`: `LLMRawDecision`/`LLMDecisionContext` with `extra="forbid"` schema validation, NaN/Infinity rejection, and numeric-sanity checks (zone bounds within 50% of current price, directionally correct stop/target relative to action) — hallucination defense via `UNKNOWN` over invention.
  - `app/ai_advisory/cache.py`, `rate_limit.py`, `budget.py`, `cost.py`: fingerprint/TTL decision cache, per-minute/hour/concurrency rate limiting, daily/monthly/per-request budget guard, token/cost estimation — a rejected pre-check never itself counts as spend.
  - `app/ai_advisory/triggers.py`: event-driven `TriggerEvaluator` across 4 analysis modes (`REALTIME_LIGHT`/`TRADE_SETUP`/`PERIODIC_DEEP`/`POST_TRADE`) — proven not to call the LLM on every tick.
  - `app/ai_advisory/agreement.py` + `policy.py`: neutral `EvidenceAgreementScore`/`DecisionQuality` scoring; `DefaultDecisionPolicy` implementing the Strategy+Forecast+LLM combination rules (an LLM-only opinion is never sufficient, per ADR-004).
  - `app/ai_advisory/audit.py` + `post_trade.py`: append-only `AuditTrail`, `DecisionOutcome` research tracking, non-mutating post-trade analysis.
  - `app/ai_advisory/security_guard.py`: import-boundary + credential-shaped-field checks backing new CRITICAL SECURITY TESTS.
  - `app/api/v1/ai_router.py`: unauthenticated, in-process FastAPI endpoints (`/api/v1/ai/analyze`, `/decisions`, `/decisions/{id}`, `/budget`).
  - `backend/tests/`: 141 new tests (unit/security/prompt-injection/integration) covering evidence/schema/validator correctness, cache/rate-limit/budget behavior, trigger gating, decision-policy worked examples, provider failure modes with retry-then-fallback, adversarial prompt-injection scenarios, and an end-to-end integration test wiring a real Strategy Engine signal through to a decision. `ruff`, `black`, `isort`, `mypy --strict` all clean. 263 backend tests total.
  - New docs: `docs/llm-architecture.md` — architecture, design rationale, known limitations; `docs/llm-model-selection.md` — provider/model research and selection rationale.
  - Backend dependencies: added `pydantic-settings`, `httpx` (moved to main), `pytest-asyncio`.
- Documentation updates reflecting the above: `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md` §9.4, `API_REFERENCE.md` §5a, `DATABASE.md` (`advisory_opinions`), `TESTING.md` §5/§8, `SECURITY.md` §9a, `TASKS.md`, `ROADMAP.md` (Phase 9 note), `DECISIONS.md` (ADR-010), `README.md`.

### Notes — 2026-08-08
- This module was built under a task-supplied label of "Phase 8," which does **not** match this repository's own `ROADMAP.md`/`TASKS.md` phase numbering (Phase 9 = AI Advisory Layer there; Phase 8 = Forecasting Models). See `docs/llm-architecture.md` §0 and `DECISIONS.md` ADR-010 for the full accounting. It does **not** satisfy `ROADMAP.md` Phases 1–3, 5, 6, 7, 8, or 10 — those remain fully pending. No database, exchange integration, authentication, frontend, or live trading path was added; `LIVE_TRADING_ENABLED`/live execution remain unimplemented (there is no execution engine at all yet).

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
