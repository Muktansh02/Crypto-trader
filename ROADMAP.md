# ROADMAP.md — Phased Delivery Plan

Each phase lists Objectives, Deliverables, Dependencies, Acceptance Criteria, and an Estimated Effort (rough sizing in engineer-weeks for a single senior full-stack engineer working solo; parallelizable across specialists as the team grows). Phases are intentionally sequential where risk demands it (e.g., Risk Engine before Live Trading) and can overlap where independent (e.g., Frontend Dashboard can start once core APIs stabilize, in parallel with Forecasting).

Phase 0 is complete. All others are pending and unstarted.

---

## Phase 0 — Planning & Architecture ✅ COMPLETE

- **Objectives:** Produce a complete, reviewable software architecture and documentation suite before any code is written.
- **Deliverables:** `CLAUDE.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `TASKS.md`, `CHANGELOG.md`, `README.md`, `DECISIONS.md`, `ROADMAP.md`, `SECURITY.md`, `RISK_ENGINE.md`, `API_REFERENCE.md`, `DATABASE.md`, `DEPLOYMENT.md`, `TESTING.md`, `CONTRIBUTING.md`.
- **Dependencies:** None.
- **Acceptance Criteria:** All 15 documents exist, are internally consistent, and are committed to `main`/feature branch. No application code included.
- **Estimated Effort:** 1 week.

---

## Phase 1 — Foundations

- **Objectives:** Stand up the repository skeleton, developer tooling, and the base infrastructure every later phase depends on.
- **Deliverables:**
  - Backend/frontend folder scaffolding matching `CLAUDE.md` §6.
  - `docker-compose` dev environment (API, frontend, PostgreSQL+TimescaleDB, Redis).
  - CI pipeline (GitHub Actions): lint, type-check, unit tests, build, on every PR.
  - Configuration/secrets management (`pydantic-settings`, `.env.example`, secrets never committed).
  - Base database schema + Alembic migrations for `users`, `accounts`, `roles`.
  - Authentication skeleton: JWT issuance/refresh, password hashing, RBAC scaffolding (`admin`/`trader`/`viewer`).
  - Structured logging setup (`structlog` or equivalent) wired into FastAPI.
- **Dependencies:** Phase 0.
- **Acceptance Criteria:** `docker-compose up` brings up a working API that responds to a health-check endpoint, connects to the DB and Redis, and enforces JWT auth on a protected sample route. CI is green on a trivial PR.
- **Estimated Effort:** 2–3 weeks.

---

## Phase 2 — Exchange Integration Layer

- **Objectives:** Implement the exchange-agnostic adapter interface and the first concrete CoinDCX adapter.
- **Deliverables:**
  - `IExchangeAdapter` interface + shared domain models (`Ticker`, `OrderBook`, `Candle`, `OrderRequest`, `OrderResult`, `AccountBalance`).
  - `CoinDCXAdapter`: auth (HMAC signing), balance/ticker/orderbook/OHLCV retrieval, order placement/cancellation/status, WebSocket market-data and account-update subscriptions, reconnection/backoff, error mapping.
  - Adapter factory/registry resolving the active adapter from config.
  - Encrypted storage and retrieval of exchange API credentials (builds on Phase 1 auth).
- **Dependencies:** Phase 1.
- **Acceptance Criteria:** Integration tests against CoinDCX's sandbox/testnet (or recorded fixtures where no sandbox exists) cover balance retrieval, order placement/cancel, and market-data streaming. No CoinDCX-specific code exists outside `exchanges/coindcx/`.
- **Estimated Effort:** 3 weeks.

---

## Phase 3 — Market Data & Storage

- **Objectives:** Reliable ingestion, normalization, and storage of live and historical market data.
- **Deliverables:**
  - Market Data Service consuming the CoinDCX adapter's live feed and persisting normalized ticks/candles to TimescaleDB hypertables.
  - Historical OHLCV backfill job (on-demand + scheduled).
  - Redis caching for hot ticker/orderbook snapshots.
  - Retention/continuous-aggregate policies for multi-timeframe candles.
- **Dependencies:** Phase 2.
- **Acceptance Criteria:** Live candles for a configured symbol set are persisted continuously with no gaps under normal operation; a backfill job can populate N months of historical OHLCV on demand; query latency for a 1-year daily-candle range is sub-second.
- **Estimated Effort:** 2 weeks.

---

## Phase 4 — Strategy Engine & Technical Indicators

- **Objectives:** Pluggable strategy framework and a shared indicator library.
- **Deliverables:**
  - `IStrategy` interface, `StrategySignal` model.
  - Indicator library (SMA/EMA, RSI, MACD, Bollinger Bands, ATR, volume-based indicators), computed and cached per timeframe.
  - At least 2 reference deterministic strategies (e.g., trend-following and mean-reversion) for validation.
  - Strategy configuration storage (DB-backed, versioned parameters).
- **Dependencies:** Phase 3.
- **Acceptance Criteria:** Reference strategies produce signals against historical data matching hand-verified expected output on a known fixture window; strategy parameters are editable without code changes.
- **Estimated Effort:** 2–3 weeks.
- **Implementation note:** the core logic (`IStrategy`, indicator library, 5 reference strategies exceeding the 2 required, regime detection, signal ensemble/filters) was prototyped standalone ahead of this phase's real dependencies — see `docs/strategy-engine.md` and `TASKS.md`. This phase is not complete until it is integrated with DB-backed config (Phase 1) and real market data (Phase 3); the acceptance criteria above are unchanged.

---

## Phase 5 — Risk Engine

- **Objectives:** Implement the mandatory, non-bypassable risk gate described in `RISK_ENGINE.md`.
- **Deliverables:**
  - Position sizing (fixed-fractional, volatility-adjusted).
  - Exposure caps (per-asset, per-strategy, portfolio-level).
  - Max daily loss / drawdown circuit breaker with auto-flatten.
  - Stop-loss/take-profit and trailing-stop enforcement.
  - Manual + automatic kill switch.
  - Per-mode (Demo/Forward-Test/Live) configurable limits with the Live ≤ Forward-Test-validated constraint enforced.
- **Dependencies:** Phase 4 (needs `StrategySignal`/decision shape), Phase 1 (config/DB).
- **Acceptance Criteria:** Unit tests demonstrate every risk rule vetoing or downsizing a trade in isolation; an integration test proves the kill switch blocks all new orders platform-wide within one polling cycle.
- **Estimated Effort:** 2–3 weeks.
- **Implementation note:** the core logic (capital reservation, position sizing — fixed-capital/%, risk-per-trade, ATR-based, volatility-/confidence-/liquidity-adjusted —, exposure/single-asset/correlated-group caps, daily/weekly loss limits, drawdown circuit breaker, all nine circuit breaker types, emergency stop, kill switch, versioned `RiskConfiguration`, full audit logging) was prototyped standalone ahead of this phase's real dependencies — see `docs/risk-engine.md` and `TASKS.md`. This phase is not complete until it is integrated with DB-backed configuration (Phase 1), a real Portfolio Service for exposure/PnL (Phase 13), and the Execution Engine (Phase 6); the acceptance criteria above are unchanged. The integration test proving the kill switch blocks all new orders exists today against the standalone engine (`tests/integration/test_risk_pipeline.py::test_kill_switch_blocks_new_entries_but_not_exits`); it will need re-running against the real Execution Engine once Phase 6 exists.

---

## Phase 6 — Execution Engine & Demo Trading

- **Objectives:** Order Management System and the first fully working end-to-end mode: Demo Trading.
- **Deliverables:**
  - OMS with idempotent submission, retry/backoff, reconciliation loop.
  - `SimulatedExecutionAdapter` (fills against live market data, no real orders).
  - Demo mode wiring: Strategy Engine → Risk Engine → Execution Engine (simulated) → Portfolio.
- **Dependencies:** Phases 2, 4, 5.
- **Acceptance Criteria:** A user can enable a strategy in Demo mode and observe simulated orders, fills, and portfolio updates end-to-end via API, matching risk-engine-approved decisions exactly.
- **Estimated Effort:** 2–3 weeks.

---

## Phase 7 — Backtesting Engine

- **Objectives:** Historical simulation through the identical pipeline used for Demo/Live.
- **Deliverables:**
  - Vectorized and event-driven backtest modes.
  - No-look-ahead-bias enforcement via simulation-clock-windowed data access.
  - Backtest job runner + result persistence, reusing the Analytics report format.
- **Dependencies:** Phases 3, 4, 5, 6 (reuses `SimulatedExecutionAdapter`).
- **Acceptance Criteria:** A backtest over a known historical window reproduces expected trade counts/PnL on a fixed reference strategy (regression-tested); results format matches Forward-Test/Live analytics output.
- **Estimated Effort:** 3 weeks.

---

## Phase 8 — Forecasting Models

- **Objectives:** Serve pre-trained forecasting models as one signal source into the Decision Pipeline.
- **Deliverables:**
  - `ForecastingService` interface (`predict(symbol, horizon) -> Forecast`).
  - Model registry/versioning approach (tooling choice recorded in `DECISIONS.md`).
  - At least one trained baseline model integrated (offline-trained, artifact loaded at inference time).
- **Dependencies:** Phase 3 (historical data for training/evaluation).
- **Acceptance Criteria:** `ForecastingService.predict` returns a versioned, confidence-annotated forecast for a configured symbol within an agreed latency budget; swapping the underlying model implementation requires no caller changes.
- **Estimated Effort:** 3–4 weeks (excludes offline model research/training time, which is a separate, ongoing research track).

---

## Phase 9 — AI Advisory Layer (Claude Integration)

- **Objectives:** Optional, non-authoritative Claude-based market analysis feeding the Decision Pipeline.
- **Deliverables:**
  - Structured prompt/response schema (`AdvisoryOpinion`: stance, confidence, rationale).
  - Async, cached, rate-limited Claude API integration that never blocks the core pipeline.
  - Per-strategy `advisory_enabled` / `advisory_weight` configuration.
  - Full logging of prompts/responses for audit, with secrets/PII exclusion.
- **Dependencies:** Phase 3 (market context to summarize), Phase 4 (slot in the pipeline).
- **Acceptance Criteria:** Disabling the Advisory Layer entirely leaves the pipeline fully functional; a simulated Claude API outage/timeout does not delay or block trade decisions beyond a configured advisory timeout.
- **Estimated Effort:** 2 weeks.

---

## Phase 10 — Decision Pipeline (Signal Aggregation)

- **Objectives:** Combine Strategy, Forecasting, Advisory, and Risk inputs into a single auditable `TradeDecision`.
- **Deliverables:**
  - Signal Aggregator with configurable, documented weighting/voting scheme.
  - `TradeDecision` model + immutable Decision Audit Log persistence.
  - Full wiring: all upstream signal sources → Aggregator → Risk Gate → Execution.
- **Dependencies:** Phases 4, 5, 8, 9.
- **Acceptance Criteria:** Every decision (traded or not) is reconstructable from the audit log, including each contributing signal and the risk check outcome; changing aggregation weights is a config change, not a code change.
- **Estimated Effort:** 2–3 weeks.

---

## Phase 11 — Forward Testing

- **Objectives:** Continuous, unattended paper-trading validation against live data before Live promotion.
- **Deliverables:**
  - Forward-Test Runner (scheduler-driven), reusing the full pipeline with `SimulatedExecutionAdapter` fed live data.
  - Promotion policy engine: minimum duration + performance thresholds + risk-limit compliance gating Live eligibility.
- **Dependencies:** Phases 6, 7, 10.
- **Acceptance Criteria:** A strategy cannot be flagged Live-eligible until it has satisfied the configured Forward-Test policy; policy violations are visible in the dashboard and audit log.
- **Estimated Effort:** 2 weeks.

---

## Phase 12 — Live Trading Enablement

- **Objectives:** Enable real-money execution via CoinDCX, gated by everything above.
- **Deliverables:**
  - `LiveExecutionAdapter` wired to the CoinDCX adapter's order endpoints.
  - Mandatory MFA + explicit opt-in step before an account can trade Live.
  - Additional Live-only safeguards: tighter default risk limits, manual kill switch prominent in UI, real-time alerting on every Live order.
- **Dependencies:** Phases 5, 6, 10, 11, and `SECURITY.md` controls in place.
- **Acceptance Criteria:** A strategy can only reach Live after passing Forward-Test promotion criteria; a full audit trail exists for every Live order; kill switch verified to halt Live trading within one polling cycle in a staged test.
- **Estimated Effort:** 2–3 weeks.

---

## Phase 13 — Portfolio Management & Analytics

- **Objectives:** Full position/PnL tracking and standard performance analytics across all modes.
- **Deliverables:**
  - Portfolio Service: positions, balances, realized/unrealized PnL, equity curve, exchange reconciliation job.
  - Analytics Service: Sharpe/Sortino, max drawdown, win rate, profit factor, exposure time, etc., shared across Backtest/Forward-Test/Live.
- **Dependencies:** Phases 6, 7, 11, 12.
- **Acceptance Criteria:** Portfolio state reconciles with exchange-reported balances within a defined tolerance; analytics for a Backtest and a Forward-Test run on the same strategy/window are computed via the identical code path.
- **Estimated Effort:** 2–3 weeks.

---

## Phase 14 — Frontend Dashboard

- **Objectives:** Full web UI covering all platform capabilities.
- **Deliverables:**
  - Live/Demo blotter, Portfolio & PnL views, Strategy lifecycle management (Draft → Backtest → Forward-Test → Live), Backtest runner UI, Risk configuration & circuit-breaker status, Decision Audit explorer, Alerts center.
  - Auth flows (login, MFA for Live), RBAC-aware views.
- **Dependencies:** Can start once core APIs from Phases 4–7 stabilize; full feature parity depends on Phases 10–13.
- **Acceptance Criteria:** A trader can, without touching the API directly, configure a strategy, backtest it, forward-test it, review the decision audit trail, and (once eligible) enable it Live — all from the UI.
- **Estimated Effort:** 5–6 weeks (can overlap with Phases 8–13).

---

## Phase 15 — Notifications & Alerting

- **Objectives:** Timely alerts for trade execution, risk breaches, and system errors.
- **Deliverables:** Notification Service (email + webhook at minimum, push optional later), event triggers wired from Execution/Risk/system health.
- **Dependencies:** Phase 10 (decision/order events to hook into).
- **Acceptance Criteria:** A risk-limit breach and a Live order fill each generate a delivered notification within a defined SLA in a staged test.
- **Estimated Effort:** 1–2 weeks.

---

## Phase 16 — Observability

- **Objectives:** Production-grade monitoring, metrics, and tracing.
- **Deliverables:** Prometheus metrics export, Grafana dashboards, structured log aggregation, error tracking (e.g., Sentry), health/readiness probes for all services.
- **Dependencies:** Phase 1 (logging foundation), meaningful once Phases 2–13 produce real traffic to observe.
- **Acceptance Criteria:** On-call can answer "is the platform healthy" and "why did trading pause" from dashboards alone, without reading raw logs.
- **Estimated Effort:** 2 weeks.

---

## Phase 17 — Security Hardening & Audit

- **Objectives:** Formal security review against `SECURITY.md` before any real funds are at risk.
- **Deliverables:** Dependency vulnerability scanning in CI, secrets-scanning in CI, penetration-test pass (internal or third-party) on auth and order-placement paths, review of encryption-at-rest for exchange credentials.
- **Dependencies:** Phase 12 substantially complete (Live trading code exists to audit).
- **Acceptance Criteria:** No critical/high findings open against the Live trading path; documented remediation for any medium findings.
- **Estimated Effort:** 2 weeks, ideally with an external reviewer.

---

## Phase 18 — Production Deployment

- **Objectives:** Reliable, scalable production hosting.
- **Deliverables:** Kubernetes manifests (or chosen managed platform equivalent), managed PostgreSQL/Timescale + Redis, CI/CD promotion pipeline (staging → production), rollback procedure, backup/restore verified.
- **Dependencies:** Phases 1–17 substantially complete.
- **Acceptance Criteria:** A production deploy can be performed and rolled back without downtime to market-data ingestion or open-position tracking; a restore-from-backup drill succeeds.
- **Estimated Effort:** 2–3 weeks.

---

## Phase 19 — Documentation Finalization & Handover

- **Objectives:** Ensure all documentation reflects the as-built system.
- **Deliverables:** Full pass over all 15 root docs to reconcile plan-vs-actual; `API_REFERENCE.md` complete and accurate; runbooks in `DEPLOYMENT.md` verified against real production steps.
- **Dependencies:** Phase 18.
- **Acceptance Criteria:** A new engineer can onboard using only the documentation set and reach a working local dev environment plus an understanding of production operations.
- **Estimated Effort:** 1 week.

---

## Cross-Cutting Notes

- **Testing and documentation are not a separate phase** — every phase above includes them as acceptance-criteria prerequisites, per the non-negotiable project rules in `CLAUDE.md`.
- **Live Trading (Phase 12) cannot start early.** It is intentionally gated behind Risk Engine (5), Execution+Demo (6), Backtesting (7), Decision Pipeline (10), and Forward Testing (11) — this ordering is a risk-management decision, not a scheduling default, and should not be compressed.
