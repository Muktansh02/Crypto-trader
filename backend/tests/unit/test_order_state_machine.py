from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.trading import Order, OrderSide, OrderStatus, OrderType
from app.execution.state_machine import InvalidOrderStateTransition, can_transition, transition


def make_order(**overrides) -> Order:
    defaults = dict(
        account_id="acct-1",
        symbol="BTC-INR",
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        requested_quantity=Decimal(1),
    )
    defaults.update(overrides)
    return Order(**defaults)


ALL_STATUSES = list(OrderStatus)

VALID_PAIRS = [
    (OrderStatus.CREATED, OrderStatus.SUBMITTED),
    (OrderStatus.CREATED, OrderStatus.REJECTED),
    (OrderStatus.CREATED, OrderStatus.FAILED),
    (OrderStatus.SUBMITTED, OrderStatus.OPEN),
    (OrderStatus.SUBMITTED, OrderStatus.REJECTED),
    (OrderStatus.SUBMITTED, OrderStatus.FAILED),
    (OrderStatus.SUBMITTED, OrderStatus.FILLED),
    (OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED),
    (OrderStatus.OPEN, OrderStatus.FILLED),
    (OrderStatus.OPEN, OrderStatus.CANCELLED),
    (OrderStatus.OPEN, OrderStatus.EXPIRED),
    (OrderStatus.OPEN, OrderStatus.FAILED),
    (OrderStatus.PARTIALLY_FILLED, OrderStatus.PARTIALLY_FILLED),
    (OrderStatus.PARTIALLY_FILLED, OrderStatus.FILLED),
    (OrderStatus.PARTIALLY_FILLED, OrderStatus.CANCELLED),
    (OrderStatus.PARTIALLY_FILLED, OrderStatus.EXPIRED),
]


@pytest.mark.parametrize("start,target", VALID_PAIRS)
def test_valid_transitions(start, target):
    assert can_transition(start, target) is True
    order = make_order(status=start)
    transition(order, target)
    assert order.status == target


@pytest.mark.parametrize(
    "start,target",
    [(s, t) for s in ALL_STATUSES for t in ALL_STATUSES if (s, t) not in VALID_PAIRS],
)
def test_invalid_transitions_rejected(start, target):
    assert can_transition(start, target) is False
    order = make_order(status=start)
    with pytest.raises(InvalidOrderStateTransition):
        transition(order, target)
    # state must be unchanged after a rejected transition
    assert order.status == start


@pytest.mark.parametrize(
    "terminal",
    [
        OrderStatus.FILLED,
        OrderStatus.CANCELLED,
        OrderStatus.EXPIRED,
        OrderStatus.REJECTED,
        OrderStatus.FAILED,
    ],
)
def test_terminal_states_have_no_outgoing_transitions(terminal):
    for target in ALL_STATUSES:
        assert can_transition(terminal, target) is False


def test_order_is_terminal_property():
    order = make_order(status=OrderStatus.FILLED)
    assert order.is_terminal is True
    order2 = make_order(status=OrderStatus.OPEN)
    assert order2.is_terminal is False


def test_remaining_quantity():
    order = make_order(requested_quantity=Decimal(5))
    order.filled_quantity = Decimal("1.5")
    assert order.remaining_quantity == Decimal("3.5")
