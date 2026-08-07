"""Risk integration boundary (repo ROADMAP.md Phase 5 — full Risk Engine).

Only `RiskDecision` and the `RiskGate` protocol exist as the boundary every
`TradeDecision` must pass through (ARCHITECTURE.md §10, DECISIONS.md ADR-004).
`BasicDemoRiskGate` is a deliberately minimal implementation limited to the
account-level limits a Demo Account is configured with (max position size,
max open positions, available balance) — it is NOT the mandatory,
non-bypassable, multi-mode Risk Engine specified in `RISK_ENGINE.md`
(position sizing formulas, exposure caps, drawdown circuit breakers, kill
switch). Building that out is explicit repo Phase 5 scope and out of bounds
here per the task spec ("Do not build the complete risk engine yet. Only
create the integration boundary.").
"""
