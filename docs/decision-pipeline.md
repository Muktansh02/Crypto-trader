# Decision Pipeline

**This file did not exist anywhere in this repository before the session that
built the Research Lab / Strategy Validation work (external task label
"Phase 12") — a discrepancy first documented in `DECISIONS.md` ADR-034,
which found the same gap for a prior session's "Phase 11" task brief. Both
task briefs referenced `docs/decision-pipeline.md` as if it already existed;
it did not, on any branch. This file exists to close that gap with a short
index rather than a full duplicate of the authoritative document below.**

## Where the real design doc is

`docs/autonomous-demo.md` is the Decision Pipeline's actual, authoritative
design document — written when the Decision Pipeline and Autonomous Demo
Trading Orchestrator were built (`ROADMAP.md` Phase 10, external task label
"Phase 10"). Read that file for:

- The full Strategy → Forecast → AI Advisory → Signal Aggregator → Risk
  Engine → Execution flow (`backend/app/decision_pipeline/pipeline.py::DecisionPipeline.evaluate()`).
- `TradeDecision`/`DecisionOutcome` — the audit model persisted per decision
  (`ExecutionEvent` rows, reused rather than a new table — `DATABASE.md`
  §3.2).
- The DEMO-ONLY safety boundary (`assert_demo_only()`, triple-layered with
  `Settings.live_trading_enabled` and the Risk Engine's own clamp).
- `TradingOrchestrator` — the continuous loop that drives the pipeline from
  polled market data.
- Known limitations (§16): no frontend dashboard, no WebSocket push, the two
  risk gates (`BasicDemoRiskGate`/`RiskEngine`) still not unified, and more.

## What consumes the Decision Pipeline today

- `TradingOrchestrator` (`backend/app/orchestrator/`) — continuous, DEMO-ONLY
  bot loop, `docs/autonomous-demo.md`.
- `ForwardTestRunner` (`backend/app/forward_testing/`) — reuses
  `DecisionPipeline` unmodified for real-time-polled paper trading,
  `docs/forward-testing.md`.
- The Research Lab (`backend/app/research/`) does **not** call
  `DecisionPipeline` directly — `app/research/pipeline.py` is a
  research-only, historical-backtest wiring of the same underlying
  components (Strategy/Forecast/AI-Advisory/Risk) for ablation studies,
  never a live/demo order-placement path. See `docs/research-lab.md` §2 for
  exactly what it reuses vs. builds fresh.

## Related documents

- `docs/autonomous-demo.md` — the Decision Pipeline / Orchestrator's own
  design doc (authoritative).
- `docs/forward-testing.md` — the Forward Testing Runner that reuses the
  Decision Pipeline unmodified.
- `docs/research-lab.md` — the Research Lab's research-only reuse of the
  same components.
- `DECISIONS.md` ADR-032 (Signal Aggregator reuses `DefaultDecisionPolicy`),
  ADR-033 (Risk Engine wired upstream of `DemoAccountService.place_order`),
  ADR-034 (this file's own history).
