"""System operational state — the fail-closed gate every new-order path must
consult (task spec §"BUSINESS CONTINUITY": "The system should fail closed:
When uncertain: NO NEW TRADE.").

In-memory, process-local, thread-safe (mirrors `app/risk/pipeline.py`'s own
scope note: this is the same class of single-process state the rest of the
platform already accepts — see `docs/risk-engine.md` Sec 13). A future
multi-process deployment would need to make this DB/Redis-backed; documented
as a known limitation, not silently assumed away.
"""

from __future__ import annotations

import datetime as dt
import threading
from collections import deque
from dataclasses import dataclass
from enum import Enum


class OperationalState(str, Enum):
    #: Everything healthy — new orders permitted (subject to the Risk
    #: Engine's own independent checks, which this state never bypasses).
    NORMAL = "NORMAL"
    #: A non-fatal component is unhealthy (e.g. market data stale). New
    #: orders blocked; existing positions remain monitored.
    DEGRADED = "DEGRADED"
    #: A fatal condition (DB unreachable, watchdog escalation, manual
    #: emergency stop) — new orders blocked.
    HALTED = "HALTED"
    #: Operator-initiated (task spec §"MAINTENANCE MODE"). New orders
    #: blocked; dashboard/reads remain available.
    MAINTENANCE = "MAINTENANCE"


@dataclass(frozen=True)
class StateTransition:
    state: OperationalState
    previous_state: OperationalState
    reason: str
    actor: str
    at: dt.datetime


class SystemStateService:
    """Single source of truth for "is it safe to place a new order right
    now". Every mutating demo-order path must call `blocks_new_orders()`
    (or `raise_if_blocked()`) before touching the execution engine — see
    `app/services/demo_account_service.py::place_order`.
    """

    def __init__(self, *, maintenance_mode: bool = False, history_limit: int = 200) -> None:
        self._lock = threading.Lock()
        initial = OperationalState.MAINTENANCE if maintenance_mode else OperationalState.NORMAL
        self._state = initial
        self._history: deque[StateTransition] = deque(maxlen=history_limit)
        self._history.append(
            StateTransition(
                state=initial,
                previous_state=initial,
                reason="startup",
                actor="system",
                at=dt.datetime.now(dt.UTC),
            )
        )

    @property
    def state(self) -> OperationalState:
        with self._lock:
            return self._state

    def blocks_new_orders(self) -> bool:
        return self.state != OperationalState.NORMAL

    def set_state(
        self, state: OperationalState, *, reason: str, actor: str = "system"
    ) -> StateTransition:
        with self._lock:
            transition = StateTransition(
                state=state,
                previous_state=self._state,
                reason=reason,
                actor=actor,
                at=dt.datetime.now(dt.UTC),
            )
            self._state = state
            self._history.append(transition)
            return transition

    def history(self, limit: int = 50) -> list[StateTransition]:
        with self._lock:
            items = list(self._history)
        return items[-limit:]
