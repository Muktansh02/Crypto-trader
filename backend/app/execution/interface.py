"""`ExecutionEngine` — the shared shape `DemoExecutionEngine` (fully
implemented, this phase) and a future `LiveExecutionEngine` (repo ROADMAP.md
Phase 12, permanently stubbed here — see `live_engine.py`) both present to
callers, per the task spec's "CORE PRINCIPLE": the same conceptual pipeline
(Strategy -> Signal -> Order Request -> Risk Engine -> Execution Interface)
should eventually be usable by either implementation.

This is a narrow structural contract, not a place that decides *how* an
order is filled — that is each engine's own concern.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.domain.trading import Order


class ExecutionEngine(ABC):
    @abstractmethod
    async def cancel_order(self, order: Order, *, reason: str = "", **context) -> Order: ...

    @property
    @abstractmethod
    def mode(self) -> str:
        """One of 'demo' or 'live' — surfaced in API responses and logs so a
        client can never mistake a simulated fill for a real one."""
        ...
