"""Strategy integration boundary (repo ROADMAP.md Phase 4 — Strategy Engine).

Only the interface exists in this phase: `IStrategy` and `StrategySignal`.
No concrete strategy implementation, indicator library, or strategy
configuration storage exists yet — those are repo Phase 4 scope. This
package exists so the Execution Engine (repo Phase 6, this phase) has a
stable shape to accept signals from once Phase 4 is implemented, per the
task spec's "Strategy Interface" section ("Do NOT implement complex
strategies yet. Create the infrastructure that future strategies will plug
into.").
"""
