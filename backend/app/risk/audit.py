"""Append-only, in-memory Risk Event Log (RISK_ENGINE.md/task 'Risk Event
Log', 'No Silent Overrides'). Records every `RiskDecision`, circuit-breaker
trip/reset, emergency-stop toggle, and configuration version change.

No database exists yet (`ROADMAP.md` Phase 1), so this is process-memory
only -- explicitly documented as a known limitation, same rationale as the
Strategy Engine's in-memory `StrategyConfig` (see docs/strategy-engine.md
Sec 15). The `DATABASE.md` `risk_profiles`/`audit_log`-shaped tables are
where this belongs once persistence exists; nothing here should be mistaken
for that.
"""

from __future__ import annotations

import threading

from app.domain.risk import (
    CircuitBreakerEvent,
    EmergencyStopEvent,
    RiskConfigChangeEvent,
    RiskDecision,
)

_MAX_EVENTS = 10_000


class RiskEventLog:
    """Thread-safe, bounded, append-only event store. Bounded (not
    unbounded) because this is process memory, not a database -- oldest
    events are dropped once the cap is hit rather than growing unbounded."""

    def __init__(self, *, max_events: int = _MAX_EVENTS) -> None:
        self._lock = threading.Lock()
        self._max_events = max_events
        self._decisions: list[RiskDecision] = []
        self._circuit_breaker_events: list[CircuitBreakerEvent] = []
        self._emergency_stop_events: list[EmergencyStopEvent] = []
        self._config_changes: list[RiskConfigChangeEvent] = []

    def log_decision(self, decision: RiskDecision) -> None:
        with self._lock:
            self._decisions.append(decision)
            if len(self._decisions) > self._max_events:
                self._decisions.pop(0)

    def log_circuit_breaker_event(self, event: CircuitBreakerEvent) -> None:
        with self._lock:
            self._circuit_breaker_events.append(event)
            if len(self._circuit_breaker_events) > self._max_events:
                self._circuit_breaker_events.pop(0)

    def log_emergency_stop_event(self, event: EmergencyStopEvent) -> None:
        with self._lock:
            self._emergency_stop_events.append(event)
            if len(self._emergency_stop_events) > self._max_events:
                self._emergency_stop_events.pop(0)

    def log_config_change(self, event: RiskConfigChangeEvent) -> None:
        with self._lock:
            self._config_changes.append(event)
            if len(self._config_changes) > self._max_events:
                self._config_changes.pop(0)

    def decisions(self, *, limit: int | None = None) -> tuple[RiskDecision, ...]:
        with self._lock:
            items = list(self._decisions)
        if limit is not None:
            items = items[-limit:]
        return tuple(items)

    def rejected_decisions(self, *, limit: int | None = None) -> tuple[RiskDecision, ...]:
        with self._lock:
            items = [d for d in self._decisions if d.status.value == "REJECTED"]
        if limit is not None:
            items = items[-limit:]
        return tuple(items)

    def reduced_decisions(self, *, limit: int | None = None) -> tuple[RiskDecision, ...]:
        with self._lock:
            items = [d for d in self._decisions if d.status.value == "REDUCED"]
        if limit is not None:
            items = items[-limit:]
        return tuple(items)

    def circuit_breaker_events(self) -> tuple[CircuitBreakerEvent, ...]:
        with self._lock:
            return tuple(self._circuit_breaker_events)

    def emergency_stop_events(self) -> tuple[EmergencyStopEvent, ...]:
        with self._lock:
            return tuple(self._emergency_stop_events)

    def config_changes(self) -> tuple[RiskConfigChangeEvent, ...]:
        with self._lock:
            return tuple(self._config_changes)
