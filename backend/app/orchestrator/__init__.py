"""Autonomous Demo Trading Orchestrator (repo `ROADMAP.md` Phase 10, external
task label "Phase 10"). Continuously polls market data for a configured set
of markets, drives the `app.decision_pipeline.DecisionPipeline` on each
closed candle, and periodically re-evaluates open positions' stop-loss/
take-profit/trailing-stop conditions via the existing
`DemoAccountService.evaluate_open_orders`.

DEMO-ONLY, enforced at multiple independent layers — see `safety.py`. This
module holds no reference to any order-placement-capable exchange client;
every simulated order flows through the existing `DemoExecutionEngine`
(`tests/security/test_no_live_execution.py` covers the underlying
guarantee this module inherits, not bypasses).
"""
