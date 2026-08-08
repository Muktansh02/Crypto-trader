"""In-memory decision audit trail + decision-outcome tracking.

Task requirements "DECISION AUDIT TRAIL" and "DECISION PERFORMANCE". No DB
exists in this repository yet (`ROADMAP.md` Phase 1) — this is the
in-memory shape a future `decisions`/`decision_outcomes` table
(`DATABASE.md`) would persist. Append-only by construction: `AuditTrail`
exposes no update/delete, only `record`/`get`/`list`, matching
`SECURITY.md` §7's "audit logs are append-only" requirement.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.ai_advisory.decision import LLMDecisionContext


@dataclass(frozen=True)
class DecisionOutcome:
    """Research-only record of what actually happened after a decision.
    Never assumes every decision was actually traded — see
    `was_executed`."""

    decision_id: str
    market: str
    timestamp: datetime
    expected_direction: str
    actual_direction: str | None = None
    return_after_horizon_pct: float | None = None
    max_adverse_excursion_pct: float | None = None
    max_favorable_excursion_pct: float | None = None
    pnl_if_executed: float | None = None
    was_executed: bool = False


class AuditTrail:
    """Append-only in-memory store. `max_entries` bounds memory for a
    long-running process; oldest entries are evicted first (FIFO)."""

    def __init__(self, *, max_entries: int = 10_000) -> None:
        self._max_entries = max_entries
        self._decisions: dict[str, LLMDecisionContext] = {}
        self._order: list[str] = []
        self._outcomes: dict[str, DecisionOutcome] = {}

    def record(self, decision: LLMDecisionContext) -> None:
        if decision.decision_id in self._decisions:
            raise ValueError(f"decision {decision.decision_id} already recorded (append-only)")
        self._decisions[decision.decision_id] = decision
        self._order.append(decision.decision_id)
        while len(self._order) > self._max_entries:
            oldest = self._order.pop(0)
            del self._decisions[oldest]
            self._outcomes.pop(oldest, None)

    def get(self, decision_id: str) -> LLMDecisionContext | None:
        return self._decisions.get(decision_id)

    def list(self, *, market: str | None = None, limit: int = 100) -> list[LLMDecisionContext]:
        items = [self._decisions[d] for d in reversed(self._order)]
        if market is not None:
            items = [d for d in items if d.market == market]
        return items[:limit]

    def record_outcome(self, outcome: DecisionOutcome) -> None:
        if outcome.decision_id not in self._decisions:
            raise ValueError(f"unknown decision_id {outcome.decision_id}")
        self._outcomes[outcome.decision_id] = outcome

    def get_outcome(self, decision_id: str) -> DecisionOutcome | None:
        return self._outcomes.get(decision_id)

    def __len__(self) -> int:
        return len(self._decisions)
