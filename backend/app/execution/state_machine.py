"""Order state machine (task spec §"Order States").

Valid transition graph:

    CREATED -> SUBMITTED -> OPEN -> PARTIALLY_FILLED -> FILLED
                  |            |            |
                  v            v            v
              REJECTED    CANCELLED    CANCELLED
                  |            |            |
                  v            v            v
               FAILED      EXPIRED      FILLED

Concretely (see `VALID_TRANSITIONS` below): CREATED can only advance to
SUBMITTED or REJECTED/FAILED (pre-flight validation failure). SUBMITTED can
advance to OPEN (accepted into the simulated book) or REJECTED/FAILED. OPEN
and PARTIALLY_FILLED can advance to each other, to FILLED, or to
CANCELLED/EXPIRED. Every terminal status (`TERMINAL_ORDER_STATUSES`) has no
outgoing transitions at all — once FILLED/CANCELLED/EXPIRED/REJECTED/FAILED,
an order is immutable for the rest of its lifetime.
"""

from __future__ import annotations

from app.domain.trading import TERMINAL_ORDER_STATUSES, Order, OrderStatus

VALID_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.CREATED: frozenset(
        {OrderStatus.SUBMITTED, OrderStatus.REJECTED, OrderStatus.FAILED}
    ),
    OrderStatus.SUBMITTED: frozenset(
        {OrderStatus.OPEN, OrderStatus.REJECTED, OrderStatus.FAILED, OrderStatus.FILLED}
    ),
    OrderStatus.OPEN: frozenset(
        {
            OrderStatus.PARTIALLY_FILLED,
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.EXPIRED,
            OrderStatus.FAILED,
        }
    ),
    OrderStatus.PARTIALLY_FILLED: frozenset(
        {
            OrderStatus.PARTIALLY_FILLED,
            OrderStatus.FILLED,
            OrderStatus.CANCELLED,
            OrderStatus.EXPIRED,
        }
    ),
    OrderStatus.FILLED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
    OrderStatus.EXPIRED: frozenset(),
    OrderStatus.REJECTED: frozenset(),
    OrderStatus.FAILED: frozenset(),
}


class InvalidOrderStateTransition(Exception):
    def __init__(self, current: OrderStatus, target: OrderStatus, order_id: str | None = None):
        self.current = current
        self.target = target
        self.order_id = order_id
        super().__init__(
            f"invalid order state transition {current.value} -> {target.value}"
            + (f" (order_id={order_id})" if order_id else "")
        )


def can_transition(current: OrderStatus, target: OrderStatus) -> bool:
    if current == target and current == OrderStatus.PARTIALLY_FILLED:
        # A second partial fill re-entering PARTIALLY_FILLED is a valid,
        # expected self-loop (task spec: multiple partial fills accumulate).
        return True
    return target in VALID_TRANSITIONS.get(current, frozenset())


def transition(order: Order, target: OrderStatus) -> Order:
    """Validates and applies a status transition in place, returning the
    same `Order` instance for call-site convenience. Raises
    `InvalidOrderStateTransition` rather than silently clamping — callers
    must never construct an order in an impossible state."""
    if order.status in TERMINAL_ORDER_STATUSES:
        raise InvalidOrderStateTransition(order.status, target, order.order_id)
    if not can_transition(order.status, target):
        raise InvalidOrderStateTransition(order.status, target, order.order_id)
    order.status = target
    return order
