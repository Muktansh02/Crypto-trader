# RISK_ENGINE.md — Risk Engine Specification

The Risk Engine is the platform's non-negotiable safety layer. It is consulted on **every** `TradeDecision`, in **every** mode (Demo, Forward-Test, Live), with no code path allowed to bypass it. See `ARCHITECTURE.md` §10 and `DECISIONS.md` ADR-004 for how it fits the Decision Pipeline.

Status: **two gates exist, both now real, still not unified.** `backend/app/risk/interface.py` defines `RiskDecision`/`RiskGate` (one-directional authority — approve/reduce/reject, never upgrade) and `BasicDemoRiskGate` — a deliberately minimal implementation limited to a Demo Account's own configured account-level limits (max position size %, max open positions, max capital deployed %, available cash/asset balance) — and this is the gate `DemoExecutionEngine`'s (repo Phase 6) order path runs internally today, see `DECISIONS.md` ADR-019. Separately, a **fuller `RiskEngine`** (`backend/app/{domain/risk.py,risk}`, mounted at `/api/v1/risk`) implements this document's full scope — position sizing, capital reservation, exposure/drawdown/daily-loss circuit breakers, emergency stop, kill switch, and full audit logging, real and tested. As of the Decision Pipeline (`ROADMAP.md` Phase 10, `docs/autonomous-demo.md`), this fuller `RiskEngine` **is genuinely wired in front of every order the Autonomous Demo Trading Orchestrator places** — `app.decision_pipeline.pipeline.DecisionPipeline` calls `RiskEngine.evaluate()` itself, upstream of `DemoAccountService.place_order()`, rather than being injected into `DemoExecutionEngine` (see `DECISIONS.md` ADR-033 for why). It is still not backed by a database or auth, and still not the gate `DemoExecutionEngine` consults when an order is placed *directly* (e.g. manually via the Demo Trading API, bypassing the orchestrator). See `docs/risk-engine.md` for the full implementation reference and `DECISIONS.md` ADR-030/ADR-033. This document remains the authoritative *specification*; `docs/risk-engine.md` documents the *as-built* module against it. Fully unifying the two gates into one mandatory path for *every* order-placement path (not just the orchestrator's) remains open work.

---

## 1. Purpose

Prevent catastrophic loss from any single strategy, model error, data glitch, or advisory hallucination, regardless of how confident an upstream signal is. The Risk Engine's authority is strictly one-directional: it can **veto or shrink** a proposed trade, and it can never increase size or override a veto in favor of trading.

## 2. Position Sizing

- **Fixed-fractional sizing:** risk a configurable fixed percentage of portfolio equity per trade (default conservative value set per environment; Live defaults are stricter than Demo/Forward-Test defaults).
- **Volatility-adjusted sizing:** position size scaled inversely to recent volatility (e.g., ATR-based), so size shrinks automatically in turbulent markets.
- Sizing method is selectable per strategy but bounded by a platform-wide maximum position size that no strategy configuration can exceed.

## 3. Exposure Limits

- **Per-asset exposure cap:** maximum percentage of portfolio equity in any single asset.
- **Per-strategy exposure cap:** maximum allocation to any single running strategy instance.
- **Portfolio-level gross/net exposure cap:** maximum total capital deployed at once.
- Exposure checks run against *current* portfolio state at decision time, not stale snapshots — the Risk Engine reads live Portfolio Service state synchronously as part of its gate.

## 4. Drawdown & Circuit Breakers

- **Max daily loss limit:** if realized+unrealized loss for the day crosses a configured threshold, trading is automatically halted for the remainder of the day (auto-flatten open positions is configurable per deployment; default is "no new trades," with an explicit stricter "flatten all" mode available for Live).
- **Max drawdown circuit breaker:** if portfolio equity drawdown from peak crosses a configured threshold, the platform disables trading until manually reviewed and re-enabled — this is not a same-day auto-resume.
- All circuit-breaker trips are logged, alert via the Notification Service, and are visible on the dashboard's risk status view.

## 5. Stop-Loss / Take-Profit / Trailing Stops

- Every order accepted by the Risk Engine must carry (or be assigned, per strategy configuration) a stop-loss. Orders without an enforceable stop-loss are rejected in Live mode.
- Take-profit levels are optional per strategy but recommended.
- Trailing-stop management is handled as a continuously monitored risk rule, not a one-time order parameter — the Risk Engine (or a tightly coupled monitoring job) updates trailing stops as price moves favorably.

## 6. Kill Switch

- **Manual kill switch:** a single control (API endpoint + prominent UI control, per `ROADMAP.md` Phase 12) that immediately halts all new order placement platform-wide, across all strategies and modes.
- **Automatic kill switch triggers:** drawdown circuit breaker trip, exchange connectivity loss beyond a configured threshold, repeated order rejections/errors from the exchange, detected state-reconciliation drift beyond tolerance.
- Kill switch state is checked at the very start of the Risk Engine gate, before any other rule — when tripped, every decision is vetoed, unconditionally.
- Verified (per `ROADMAP.md` Phase 5/12 acceptance criteria) to take effect within one polling cycle of being triggered.

## 7. Mode-Specific Limits

- Demo, Forward-Test, and Live each have independently configurable risk-limit profiles.
- **Constraint:** a strategy's Live risk limits may never be looser than the limits it was validated under during its qualifying Forward-Test run (enforced by the Forward-Test promotion policy, `ROADMAP.md` Phase 11). This prevents "test safe, ship risky."

## 8. Auditability

- Every Risk Engine evaluation (pass, veto, or downsize) is recorded as part of the immutable Decision Audit Log (`ARCHITECTURE.md` §9.5, `DATABASE.md`), including which specific rule(s) fired and the before/after size if downsized.
- Risk configuration changes themselves are audit-logged (who changed what limit, when, from what value to what value).

## 9. Testing Requirements

Per `TESTING.md` and `ROADMAP.md` Phase 5 acceptance criteria:
- Unit tests proving each rule independently vetoes or resizes a decision under a crafted scenario.
- Integration test proving the kill switch blocks all order placement platform-wide.
- Property-based/fuzz tests for position-sizing math to catch edge cases (zero/negative equity, extreme volatility inputs).

## 10. Non-Goals

The Risk Engine does not attempt to predict market direction, evaluate strategy quality, or replace human judgment on whether a strategy *should* run — that is the role of the Strategy/Forecasting/Advisory layers and the Forward-Test promotion policy. The Risk Engine's sole job is bounding the damage any accepted decision can do.
