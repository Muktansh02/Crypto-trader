"""Minimal synchronous in-process event bus. Handlers run inline, in
subscription order, within the caller's existing transaction/async context —
there is no background delivery, no retry, no persistence. A handler
exception is logged and does not stop delivery to remaining handlers or
propagate to the publisher, since a notification-path bug must never corrupt
or abort a trade/portfolio operation that already committed.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from typing import TypeVar

from app.core.logging import get_logger
from app.events.events import DomainEvent

logger = get_logger(__name__)

E = TypeVar("E", bound=DomainEvent)
Handler = Callable[[DomainEvent], None]


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[type, list[Handler]] = defaultdict(list)
        self._published: list[DomainEvent] = []
        self._record_history = False

    def enable_history(self, enabled: bool = True) -> None:
        """Opt-in event log, primarily for tests/replay diagnostics — not a
        substitute for the DB-backed `execution_events` audit table."""
        self._record_history = enabled

    @property
    def history(self) -> list[DomainEvent]:
        return list(self._published)

    def subscribe(self, event_type: type[E], handler: Callable[[E], None]) -> None:
        self._handlers[event_type].append(handler)  # type: ignore[arg-type]

    def publish(self, event: DomainEvent) -> None:
        if self._record_history:
            self._published.append(event)
        for handler in self._handlers.get(type(event), []):
            try:
                handler(event)
            except Exception:  # noqa: BLE001 - a subscriber bug must never break the publisher
                logger.exception("event_handler_failed", event_type=type(event).__name__)
