from __future__ import annotations

import pydantic
import pytest

from app.domain.position import PendingOrderState, PositionSide, PositionState, flat_position


def test_flat_position_can_buy_and_cannot_sell():
    pos = flat_position("BTCINR")
    assert pos.is_flat
    assert pos.can_buy()
    assert not pos.can_sell()


def test_fully_allocated_position_cannot_buy():
    pos = PositionState(
        market="BTCINR", side=PositionSide.LONG, quantity=1.0, allocated_fraction=1.0
    )
    assert not pos.can_buy(max_allocated_fraction=1.0)


def test_partially_allocated_position_can_buy_more():
    pos = PositionState(
        market="BTCINR", side=PositionSide.LONG, quantity=0.5, allocated_fraction=0.4
    )
    assert pos.can_buy(max_allocated_fraction=1.0)


def test_long_position_can_sell():
    pos = PositionState(
        market="BTCINR", side=PositionSide.LONG, quantity=1.0, allocated_fraction=1.0
    )
    assert pos.can_sell()


def test_pending_order_blocks_both_buy_and_sell():
    pos = PositionState(
        market="BTCINR",
        side=PositionSide.LONG,
        quantity=1.0,
        allocated_fraction=1.0,
        pending_order=PendingOrderState.PENDING_SELL,
    )
    assert not pos.can_buy()
    assert not pos.can_sell()
    assert pos.has_pending_order


def test_position_state_is_immutable():
    pos = flat_position("BTCINR")
    with pytest.raises(pydantic.ValidationError):
        pos.quantity = 5.0  # type: ignore[misc]
