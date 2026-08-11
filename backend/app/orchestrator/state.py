"""Bot lifecycle state machine and health snapshot — explicit states rather
than scattered booleans, per the task spec's "Bot States"/"Bot Health"
requirements."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from enum import Enum


class BotState(str, Enum):
    STOPPED = "STOPPED"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    DEGRADED = "DEGRADED"
    HALTED = "HALTED"
    ERROR = "ERROR"
    SHUTTING_DOWN = "SHUTTING_DOWN"


# States from which a transition to RUNNING (start/resume) is permitted.
_RESUMABLE_STATES = frozenset({BotState.STOPPED, BotState.PAUSED, BotState.DEGRADED})

# Valid state transitions — mirrors app/execution/state_machine.py's pattern
# (a checked graph, not free-form assignment).
_VALID_TRANSITIONS: dict[BotState, frozenset[BotState]] = {
    BotState.STOPPED: frozenset({BotState.STARTING}),
    BotState.STARTING: frozenset({BotState.RUNNING, BotState.ERROR, BotState.STOPPED}),
    BotState.RUNNING: frozenset(
        {
            BotState.PAUSED,
            BotState.DEGRADED,
            BotState.HALTED,
            BotState.ERROR,
            BotState.SHUTTING_DOWN,
        }
    ),
    BotState.PAUSED: frozenset(
        {BotState.RUNNING, BotState.HALTED, BotState.SHUTTING_DOWN, BotState.ERROR}
    ),
    BotState.DEGRADED: frozenset(
        {BotState.RUNNING, BotState.HALTED, BotState.SHUTTING_DOWN, BotState.ERROR}
    ),
    BotState.HALTED: frozenset({BotState.SHUTTING_DOWN, BotState.STOPPED}),
    BotState.ERROR: frozenset({BotState.SHUTTING_DOWN, BotState.STOPPED}),
    BotState.SHUTTING_DOWN: frozenset({BotState.STOPPED}),
}


class InvalidBotStateTransition(RuntimeError):
    pass


def can_transition(current: BotState, target: BotState) -> bool:
    return target in _VALID_TRANSITIONS.get(current, frozenset())


def transition(current: BotState, target: BotState) -> BotState:
    if not can_transition(current, target):
        raise InvalidBotStateTransition(f"cannot transition {current.value} -> {target.value}")
    return target


@dataclass
class BotHealth:
    """Mutable, in-process health snapshot. Not persisted — a restart loses
    history but not correctness (state recovery relies on the DB-backed
    demo account/order state, not this)."""

    state: BotState = BotState.STOPPED
    started_at: dt.datetime | None = None
    last_market_event_at: dt.datetime | None = None
    last_strategy_evaluation_at: dt.datetime | None = None
    last_forecast_at: dt.datetime | None = None
    last_ai_analysis_at: dt.datetime | None = None
    last_risk_evaluation_at: dt.datetime | None = None
    last_order_at: dt.datetime | None = None
    last_fill_at: dt.datetime | None = None
    last_error: str | None = None
    last_error_at: dt.datetime | None = None
    consecutive_errors: int = 0
    decisions_evaluated: int = 0
    orders_placed: int = 0
    last_reconciliation_at: dt.datetime | None = None
    reconciliation_ok: bool = True
    markets: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, object]:
        return {
            "state": self.state.value,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "last_market_event_at": _iso(self.last_market_event_at),
            "last_strategy_evaluation_at": _iso(self.last_strategy_evaluation_at),
            "last_forecast_at": _iso(self.last_forecast_at),
            "last_ai_analysis_at": _iso(self.last_ai_analysis_at),
            "last_risk_evaluation_at": _iso(self.last_risk_evaluation_at),
            "last_order_at": _iso(self.last_order_at),
            "last_fill_at": _iso(self.last_fill_at),
            "last_error": self.last_error,
            "last_error_at": _iso(self.last_error_at),
            "consecutive_errors": self.consecutive_errors,
            "decisions_evaluated": self.decisions_evaluated,
            "orders_placed": self.orders_placed,
            "last_reconciliation_at": _iso(self.last_reconciliation_at),
            "reconciliation_ok": self.reconciliation_ok,
            "markets": list(self.markets),
        }


def _iso(value: dt.datetime | None) -> str | None:
    return value.isoformat() if value is not None else None
