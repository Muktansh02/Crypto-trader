"""Decision Pipeline (`ROADMAP.md` Phase 10): combines the Strategy Engine,
Forecasting layer, AI Advisory layer, and Risk Engine into one auditable
`TradeDecision`, then — only if approved — drives the existing Demo
Execution path (`app.services.demo_account_service.DemoAccountService`).

    Strategy Signal -> Forecast (optional, downgrade-only)
                     -> AI Advisory (optional, event-triggered, downgrade-only)
                     -> SignalAggregator -> AggregatedSignal
                     -> RiskEngine.evaluate() -> RiskDecision
                     -> (if APPROVED/REDUCED) DemoAccountService.place_order()
                     -> TradeDecision (persisted as an audit ExecutionEvent)

Every step is optional except the Strategy Signal and the Risk Engine gate —
per `ARCHITECTURE.md`/`DECISIONS.md` ADR-004, no single source (especially
not the AI Advisory layer) may ever place an order on its own, and nothing
here can produce an order without a `RiskDecision` in front of it.
"""
