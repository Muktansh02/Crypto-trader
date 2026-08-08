# Risk, Position Sizing & Capital Management Engine

Status: **implemented** (this document's subject matter). Code lives under `backend/app/{domain/risk.py,risk}`. This is the reference document for the Risk Engine referenced from `ARCHITECTURE.md` §10, `RISK_ENGINE.md`, `DATABASE.md` §3 (`risk_profiles`), and `API_REFERENCE.md` §6.

---

## 0. Phase-numbering note

This engine was built under a task labeled "Phase 9 — Risk, Position Sizing & Capital Management Engine." **That label does not match this repository's own `ROADMAP.md`/`TASKS.md` phase numbering**, where Phase 5 is "Risk Engine" and Phase 9 is "AI Advisory Layer (Claude Integration)." At the time this work started, only `ROADMAP.md` Phase 0 (planning/docs) was complete, plus the standalone Strategy & Signal Intelligence Engine (see `docs/strategy-engine.md`, tracked separately from `ROADMAP.md` Phase 4). Phases 1–3 (Foundations, Exchange Integration, Market Data) still do not exist.

Rather than block on the label mismatch or fabricate Phases 1–3 to "unblock" this one, this engine follows the exact precedent set for the Strategy Engine (`DECISIONS.md` ADR-009): built as a **self-contained, dependency-free module** — no database, no exchange adapter, no auth, no live execution — that consumes the *existing* Strategy Engine's domain models (`Signal`, `PositionState`) directly rather than duplicating them. It corresponds functionally to `ROADMAP.md` Phase 5 (Risk Engine). See `DECISIONS.md` ADR-010 and `PROJECT_CONTEXT.md` for the full accounting. **Phases 1–4 (DB-backed persistence, real exchange/market data, auth) are still pending** and this module does not remove that dependency — see §15 "Known Limitations."

## 1. What this is

The mandatory, non-bypassable gate between Decision Context and an Order Proposal:

```
Strategy Signal (existing Signal model) ---+
                                            |
                                            v
                                  RiskDecisionContext
                                            |
                                            v
                                      RISK ENGINE  (app/risk/pipeline.py::RiskEngine.evaluate)
                                            |
                       +--------------------+--------------------+
                       |                    |                    |
                    REJECT               REDUCE               APPROVE
                       |                    |                    |
                       +--------------------+--------------------+
                                            |
                                            v
                                      RiskDecision
                        (consumed by a future Execution Engine —
                         not built yet, ROADMAP.md Phase 6)
```

The Risk Engine can only **veto or shrink** a proposal — never expand it. This is enforced structurally: `RiskDecision` (`app/domain/risk.py`) refuses to construct if `approved_quantity > requested_quantity` or `approved_capital > requested_capital`, independent of which code path tried.

## 2. Code map

| Module | Responsibility |
|---|---|
| `app/domain/risk.py` | `RiskDecision`, `RiskStatus`, `TriggeredRule`, `CircuitBreakerState/Event`, `EmergencyStopEvent`, `RiskConfigChangeEvent`, `CapitalSnapshot`, `ExposureSnapshot` |
| `app/risk/config.py` | `RiskConfiguration` (versioned, validated, hard-ceiling-bounded), `conservative`/`balanced`/`aggressive`/`default_safe` profile factories, `LIVE_TRADING_ENABLED`/`DEMO_ONLY` constants |
| `app/risk/context.py` | `RiskDecisionContext` — the "Decision Context" input, built on the *existing* `Signal`/`PositionState` models |
| `app/risk/position_sizing.py` | Modular sizing methods (fixed-capital/%, risk-per-trade, ATR-based, volatility-/confidence-/liquidity-adjusted) + `select_position_size` (safest wins) |
| `app/risk/rules.py` | Pure, individually-unit-tested gate checks: data quality, short-sell protection, stop-loss/take-profit/RR validation, spread/slippage/volatility/liquidity, evidence- and regime-based multipliers |
| `app/risk/state.py` | Mutable, thread-safe bookkeeping: `CapitalLedger`, `LossLimitTracker` (tz-aware daily/weekly reset), `DrawdownTracker`, `OrderFrequencyTracker`, `CooldownTracker`, `LossStreakTracker`, `CircuitBreakerRegistry`, `EmergencyStopController`, `KillSwitch`, `PositionTracker` |
| `app/risk/pipeline.py` | `RiskEngine` — orchestrates the full ordered pipeline, administrative controls, and Execution Engine bookkeeping hooks |
| `app/risk/audit.py` | `RiskEventLog` — in-memory, append-only, bounded event store (decisions, circuit-breaker trips, emergency-stop toggles, config version changes) |
| `app/risk/security_guard.py` | Import-boundary + credential-field-blocklist checks backing the CRITICAL SECURITY TESTS |
| `app/api/v1/risk_router.py`, `risk_schemas.py` | Unauthenticated in-process FastAPI endpoints over all of the above |

## 3. `RiskConfiguration`

A versioned, immutable dataclass (`app/risk/config.py`) covering every limit category from `RISK_ENGINE.md`/the task spec: capital controls (total/per-trade/portfolio-exposure/single-asset-exposure/cash-reserve/strategy-allocation), loss & drawdown limits (daily/weekly loss, max drawdown, tz-aware reset), position limits (open positions, per-asset, notional, turnover), order-frequency/duplicate protection, position-sizing parameters (risk-per-trade %, min RR, ATR multiplier, confidence floor), market-condition checks (spread, slippage, volatility, liquidity), cooldowns, loss-streak protection, data-staleness thresholds per source, regime-based multipliers, evidence-based risk bounds, and correlation/concentration limits.

Every numeric field is validated at construction (`__post_init__`): finite, non-negative where required, percentages in `[0, 1]`. **Hard platform ceilings** (module-level constants — `HARD_MAX_RISK_PER_TRADE_PCT = 5%`, `HARD_MAX_PORTFOLIO_EXPOSURE_PCT = 95%`, `HARD_MAX_SINGLE_ASSET_EXPOSURE_PCT = 60%`, `HARD_MAX_DRAWDOWN_PCT = 50%`, `HARD_MIN_CASH_RESERVE_PCT = 5%`, `HARD_MAX_DAILY_LOSS_PCT_OF_CAPITAL = 25%`, `HARD_MAX_WEEKLY_LOSS_PCT_OF_CAPITAL = 40%`, `HARD_MIN_RISK_REWARD_RATIO_FLOOR = 0.5`) are enforced unconditionally — **no profile, including `AGGRESSIVE`, can exceed them**. `RiskConfiguration.revise(actor=..., reason=..., **overrides)` is the only way to change a config: it always increments `version`, preserves `created_at`, and requires both `actor` and `reason` (RISK_ENGINE.md "No Silent Overrides" / "Configuration Versioning").

Four profiles are provided (`conservative`/`balanced`/`aggressive`/`CUSTOM` via direct construction): `conservative()` is the platform's `default_safe()` — deliberately tight, prioritizing capital preservation over theoretical maximum profit, per CLAUDE.md's non-negotiable defaults rule.

## 4. `RiskDecisionContext` — reusing the Strategy Engine, not duplicating it

Per the task's explicit instruction to reuse existing components, `RiskDecisionContext` (`app/risk/context.py`) wraps the *existing* `Signal` and `PositionState` models from the Strategy Engine rather than inventing parallel ones. Since the Forecasting Engine (Phase 8) and AI Advisory Layer (Phase 9) don't exist yet, their staleness fields (`forecast_timestamp`, `llm_timestamp`) are optional and simply skipped by the Data Quality Gate when absent — this is a documented, not silent, gap.

## 5. The pipeline (`RiskEngine.evaluate`)

Runs entirely under one lock (`RiskEngineState.lock`, an `RLock`) so "evaluate + reserve capital" is atomic end to end — see §7. Order (short-circuits to REJECT at the first failing gate, `HOLD`/exit signals pass through earlier steps only):

1. **Kill switch / emergency stop** — blocks only *new* exposure (`BUY`); protective exits (`SELL`/`CLOSE` against an open position) remain active, per RISK_ENGINE.md/task "Emergency Stop."
2. **Drawdown halt / daily & weekly loss limits** — same new-exposure-only scope.
3. **Data Quality Gate** — price validity, portfolio-state consistency, and per-source staleness (market data, strategy signal, forecast, LLM, order book, portfolio state) against configured thresholds. Any failure rejects outright; a source with no timestamp supplied (forecast/LLM, since Phases 8/9 don't exist) is skipped, never silently treated as fresh.
4. **Spot-only short protection** — a `SELL` while flat is rejected as an attempted short (`SHORT_NOT_SUPPORTED`); this project is spot-only, so autonomous entries are `BUY`-only, matching the task's explicit instruction.
5. **HOLD / no-op exits** pass through as a zero-impact `APPROVED` decision.
6. **Exits** (`SELL`/`CLOSE` against an open position) are approved at full requested quantity with zero new capital reservation.
7. **Account limits** — capital must actually be configured.
8. **Portfolio / single-asset / correlated-group exposure caps.**
9. **Position-count limits** (total open, per-asset).
10. **Liquidity / spread / slippage / volatility checks.**
11. **Circuit breakers** (system-wide) — see §8; `REPEATED_STRATEGY_LOSS` is deliberately excluded from this global gate (see §8).
12. **Strategy health / loss-streak gate** — pauses a specific strategy after its configured consecutive-loss threshold; a reduced-risk multiplier applies just below that threshold.
13. **Regime- and evidence-based risk multipliers** — `UNKNOWN` regime has a zero multiplier (reject); weak/conflicted evidence agreement rejects; strong agreement grants full (never amplified) allowed risk (RISK_ENGINE.md "Evidence-Based Risk": confidence never implies unlimited size).
14. **Stop-loss / take-profit / risk-reward validation.**
15. **Order-frequency / cooldown / duplicate-signal protection.**
16. **Position sizing** (§6) followed by **atomic capital reservation** (§7) — the only step that can still turn an otherwise-approved decision into a rejection (insufficient capital at reservation time).

## 6. Position sizing — safest wins

`app/risk/position_sizing.py` implements every method the task specifies: fixed-capital, fixed-percentage, risk-per-trade (`capital × risk_pct ÷ |entry − stop|` — matches the RISK_ENGINE.md worked example exactly: ₹100,000 capital, 1% risk, entry ₹100, stop ₹95 → 200 units), ATR-based (risk amount ÷ ATR-derived stop distance, ATR computed only from information available at decision time — no look-ahead, same contract as the Strategy Engine's indicator library), volatility-adjusted (only ever shrinks, never amplifies), confidence-adjusted (bounded to `[min_confidence_size_multiplier, 1.0]` — confidence=100% is never unlimited), and liquidity-adjusted (capped to a configurable fraction of recent volume). `select_position_size` computes every applicable method plus every hard cap (notional, remaining exposure capacity) and returns the **minimum positive candidate** — "whichever constraint is most restrictive wins."

## 7. Capital reservation — atomic, race-free

`CapitalLedger.try_reserve` (`app/risk/state.py`) either reserves the full requested amount or reserves nothing — there is no partial/racy reservation. Because `RiskEngine.evaluate` holds `RiskEngineState.lock` for the *entire* evaluate-then-reserve sequence, concurrent evaluations are fully serialized: two simultaneous proposals against the same capital pool can never both be approved for more than what's actually available. Verified by `tests/unit/test_risk_capital_concurrency.py` (including the task's exact scenarios: a single ₹20,000 request against a ₹10,000 limit, and two concurrent ₹8,000 requests against a ₹10,000 limit) and the CRITICAL tests in `tests/security/test_risk_critical.py`.

## 8. Circuit breakers & emergency stop

All nine breaker types from the task list exist (`CircuitBreakerType`): `DAILY_LOSS`, `MAX_DRAWDOWN`, `RAPID_LOSS`, `ABNORMAL_VOLATILITY`, `ABNORMAL_SPREAD`, `MARKET_DATA_FAILURE`, `EXECUTION_FAILURE`, `REPEATED_STRATEGY_LOSS`, `SYSTEM_HEALTH`. `DAILY_LOSS` and `MAX_DRAWDOWN` are tripped automatically by the engine's own bookkeeping (`record_exit`/`update_equity`); the remaining external-condition breakers (`RAPID_LOSS`, `ABNORMAL_VOLATILITY`, `ABNORMAL_SPREAD`, `MARKET_DATA_FAILURE`, `EXECUTION_FAILURE`, `SYSTEM_HEALTH`) are exposed via `RiskEngine.trip_circuit_breaker`/`reset_circuit_breaker` for whatever future monitoring component detects those conditions (Observability, `ROADMAP.md` Phase 16) to report into. **`REPEATED_STRATEGY_LOSS` is deliberately excluded from the global "block all new entries" gate** — it is enforced per-strategy via `LossStreakTracker.pause()`, so one strategy's loss streak cannot halt unrelated strategies; the breaker is still tripped and recorded for audit/observability.

Drawdown halts require **manual reset** by default (`RiskEngine.reset_drawdown_halt`) — no automatic same-day resume, per RISK_ENGINE.md/task "Drawdown Recovery."

The **emergency stop** (`EmergencyStopController`) and **kill switch** (`KillSwitch`) are independent, server-side controls, both default to inactive/off, and both block only new exposure while leaving protective exits active. The kill switch supports an environment-forced-on mode (`KillSwitch(env_forced_on=True)`) that cannot be disabled at runtime — "must not rely solely on frontend."

## 9. Safety boundary (CRITICAL)

Mirrors `app/strategies/security_guard.py`'s structural approach (`app/risk/security_guard.py`, exercised by `tests/security/test_risk_bypass.py` and `tests/security/test_risk_critical.py`):

1. **No forbidden imports.** `app/risk/` imports no execution/persistence/network module — reuses the Strategy Engine's own static scanner against the same forbidden-prefix list.
2. **No credential-shaped fields.** `RiskDecisionContext`, `RiskConfiguration`, and `RiskDecision` are checked field-by-field against a credential-keyword blocklist.
3. **Never increases risk.** `RiskDecision` cannot be constructed with `approved_* > requested_*`, or as `REJECTED` with nonzero approved amounts — checked on every construction.
4. **Live-safety.** `LIVE_TRADING_ENABLED = False` / `DEMO_ONLY = True` are module-level constants in `app/risk/config.py`; `RiskEngine.__init__` defensively raises if `LIVE_TRADING_ENABLED` is ever flipped; nothing in the engine holds or references exchange credentials; the engine has no method that places an order — it only returns a `RiskDecision` for a future Execution Engine to consume.

## 10. Audit trail

`RiskEventLog` (`app/risk/audit.py`) is an in-memory, thread-safe, bounded (`10,000` entries), append-only store for every `RiskDecision`, circuit-breaker trip/reset, emergency-stop toggle, and configuration-version change — the basis for the API's "Rejected Trade Explorer" (`GET /api/v1/risk/events/rejected`) and "Risk Rule Inspector" (`GET /api/v1/risk/circuit-breakers`) endpoints. Every `RiskDecision` carries `triggered_rules` (each with a stable `rule_id`, human-readable description, severity, and detail) so a rejection or reduction is always explainable — never a bare status code.

## 11. API layer (scope-limited)

`app/api/v1/risk_router.py` exposes config/profile management, `POST /api/v1/risk/evaluate`, exposure, circuit-breaker listing/reset, emergency-stop and kill-switch toggles, equity/exit bookkeeping hooks, and the audit-log/rejected/reduced decision listings — all backed by a single process-lifetime `RiskEngine` instance. Same documented scope limitation as the Strategy Engine's API (`docs/strategy-engine.md` §13): **no auth, no persistence** — do not deploy beyond local development/testing.

## 12. Backtest integration

`tests/integration/test_risk_backtest_integration.py` proves every `BUY`/`SELL` signal produced by the *existing* Strategy Engine backtest runner (`app/strategies/backtest.py`) can be fed through `RiskEngine.evaluate` and produces a valid, auditable `RiskDecision`. This composes the two systems rather than rewriting the backtest runner to call the Risk Engine at every simulated bar — that deeper wiring (a risk-gated event-driven backtest loop, shared with Demo/Forward-Test execution) belongs to the real Phase 7 Backtesting Engine and Phase 6 Execution Engine, neither of which exists yet. What's proven today: no format/model mismatch, and the Risk Engine treats backtest-sourced signals identically to any other source.

## 13. Determinism & concurrency

Given the same `RiskConfiguration`, `RiskEngineState`, and `RiskDecisionContext`, `evaluate()` is deterministic — no wall-clock or random dependency (the caller always supplies `as_of`). Concurrent evaluations against shared state are safe by construction (§7); `tests/unit/test_risk_capital_concurrency.py` and `tests/security/test_risk_critical.py` exercise this directly with real `threading.Thread`s, not mocks.

## 14. Testing

246 tests total across `backend/tests/{unit,integration,security}` (122 pre-existing Strategy Engine tests + 124 new Risk Engine tests), all passing; `ruff`/`black`/`isort`/`mypy --strict` all clean over `app/`. Coverage includes: every `RiskConfiguration` validation branch and hard ceiling, every position-sizing method, every state tracker (capital ledger, loss/drawdown/cooldown/frequency/streak trackers, circuit breakers, emergency stop, kill switch), every pipeline rule/branch (data quality, short-protection, exposure caps, position limits, spread/slippage/volatility/liquidity, circuit breakers, loss-streak pause, regime/evidence multipliers, stop/TP/RR validation, order-frequency/cooldown/duplicate protection, capital reservation), the full pipeline end-to-end (HOLD/exit/BUY paths, kill-switch/emergency-stop/drawdown/daily-loss/weekly-loss halts), the API layer, backtest integration, and the CRITICAL/security tests named explicitly in the task (capital safety incl. concurrency, drawdown, daily loss, stop-loss-required, live-safety, import-boundary, credential-field, never-increases-risk).

## 15. Known limitations

- **No DB-backed persistence.** `RiskConfiguration`/`RiskEngineState`/`RiskEventLog` are in-memory/process-lifetime only; `DATABASE.md`'s `risk_profiles`/`audit_log`-shaped tables are still design-only. Restarting the process loses all state (capital reservations, circuit-breaker trips, audit history) — acceptable for Demo/local development, not for a real deployment.
- **No auth.** The API layer is unauthenticated, matching the Strategy Engine's own documented gap — `actor`/`reason` fields are accepted as caller-supplied strings, not verified against an authenticated identity (Phase 1 dependency).
- **No real Portfolio Service.** Exposure/PnL/equity tracking lives in a minimal, risk-owned `RiskEngineState` (§2), not a general portfolio store — `update_equity`/`record_exit` are bookkeeping hooks meant to be called by whatever produces real PnL once a Portfolio Service exists (`ROADMAP.md` Phase 13); today, tests and the API call them directly.
- **No live order-book/liquidity data.** `recent_volume`/`spread_*`/`atr_pct` are caller-supplied fields on `RiskDecisionContext`, not fetched from a real exchange feed (Phases 2–3 dependency).
- **Lightweight, not statistically fit, correlation model.** `correlated_markets`/`correlation_scores` on `RiskDecisionContext` are caller-supplied; there is no rolling-correlation *computation* engine here — the task explicitly calls for "a lightweight rolling-correlation system where sufficient data exists," which is a Market Data Service (Phase 3) concern once real historical data exists. The Risk Engine correctly *consumes* correlation data and falls back conservatively (ignoring the group cap) when none is supplied, which is the documented, safe default.
- **No frontend dashboard.** The Risk Dashboard / Risk Rule Inspector / Rejected Trade Explorer UIs described in the task are not built — same rationale as the Strategy Engine (`docs/strategy-engine.md` §15): no frontend scaffold exists yet (`ROADMAP.md` Phase 14). The API endpoints in §11 are what a future frontend would call.
- **Whole-engine lock, not sharded.** `RiskEngine.evaluate` holds one lock for the entire pipeline, trading throughput for a simple, obviously-correct concurrency guarantee. Fine at this scope; a future high-throughput deployment might shard by account/market, which would need re-deriving the atomicity argument in §7.
- **No trailing-stop monitoring job.** Stop-loss/take-profit *validation* at decision time is implemented; a continuously-monitored trailing-stop *updater* (RISK_ENGINE.md §5) needs a running process tied to live price ticks, which belongs to Execution/Forward-Testing (Phases 6/11), not this gate.
