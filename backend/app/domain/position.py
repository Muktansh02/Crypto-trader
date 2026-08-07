"""Read-only position/portfolio context handed to strategies.

Strategies receive a `PositionState` snapshot so they can be position-aware
(e.g. don't emit BUY when already fully allocated). They can only *read* it —
there is no method here that mutates portfolio state. Actual position
management belongs to the future Portfolio Service (ROADMAP.md Phase 13);
this is a read-only projection interface strategies are allowed to depend on.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class PositionSide(str, Enum):
    FLAT = "FLAT"
    LONG = "LONG"


class PendingOrderState(str, Enum):
    NONE = "NONE"
    PENDING_BUY = "PENDING_BUY"
    PENDING_SELL = "PENDING_SELL"


class PositionState(BaseModel):
    """Immutable, point-in-time view of a strategy's position in one market.

    Spot-only for Phase 6 (no margin/short modeling): `side` is FLAT or LONG.
    """

    model_config = {"frozen": True}

    market: str
    side: PositionSide = PositionSide.FLAT
    quantity: float = Field(default=0.0, ge=0)
    average_entry_price: float | None = None
    pending_order: PendingOrderState = PendingOrderState.NONE
    allocated_fraction: float = Field(default=0.0, ge=0, le=1)

    @property
    def is_flat(self) -> bool:
        return self.side is PositionSide.FLAT and self.quantity == 0

    @property
    def has_pending_order(self) -> bool:
        return self.pending_order is not PendingOrderState.NONE

    def can_buy(self, max_allocated_fraction: float = 1.0) -> bool:
        """A spot BUY is generally invalid when already fully allocated or
        when an order is already in flight."""
        if self.has_pending_order:
            return False
        return self.allocated_fraction < max_allocated_fraction

    def can_sell(self) -> bool:
        """A spot SELL/CLOSE is invalid with no held quantity or an order in flight."""
        if self.has_pending_order:
            return False
        return self.side is PositionSide.LONG and self.quantity > 0


def flat_position(market: str) -> PositionState:
    return PositionState(market=market)
