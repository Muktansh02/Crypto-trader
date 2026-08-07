"""Position lifecycle: open / increase / reduce / close (task spec
§"Position Engine"). Spot-only, long-only — a `Fill` on the BUY side always
opens/increases a position; a `Fill` on the SELL side always reduces/closes
one. Selling more than is held is a caller-level (risk gate / execution
engine) responsibility to prevent, not something this module silently clamps
— `reduce_position` raises if asked to oversell.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.domain.trading import Fill, OrderSide, Position, utcnow
from app.portfolio.pnl import gross_pnl


def new_position(account_id: str, symbol: str) -> Position:
    return Position(account_id=account_id, symbol=symbol)


def increase_position(position: Position, fill: Fill) -> Position:
    if fill.side != OrderSide.BUY:
        raise ValueError("increase_position requires a BUY fill")
    if fill.quantity <= 0:
        raise ValueError("fill quantity must be positive")

    existing_notional = position.average_entry_price * position.quantity
    added_notional = fill.price * fill.quantity
    new_quantity = position.quantity + fill.quantity

    position.average_entry_price = (existing_notional + added_notional) / new_quantity
    position.quantity = new_quantity
    position.fees_paid += fill.fee
    if position.opened_at is None:
        position.opened_at = fill.executed_at
    position.closed_at = None
    position.updated_at = utcnow()
    return position


@dataclass(frozen=True)
class ReductionResult:
    position: Position
    realized_pnl: Decimal
    closed: bool


def reduce_position(position: Position, fill: Fill) -> ReductionResult:
    if fill.side != OrderSide.SELL:
        raise ValueError("reduce_position requires a SELL fill")
    if fill.quantity <= 0:
        raise ValueError("fill quantity must be positive")
    if fill.quantity > position.quantity:
        raise ValueError(
            f"cannot sell {fill.quantity} — position only holds "
            f"{position.quantity} of {position.symbol}"
        )

    realized = gross_pnl(
        side=OrderSide.BUY,  # closing a long: pnl = (exit - entry) * qty
        entry_price=position.average_entry_price,
        exit_price=fill.price,
        quantity=fill.quantity,
    )
    position.realized_pnl += realized
    position.fees_paid += fill.fee
    position.quantity -= fill.quantity
    position.updated_at = utcnow()

    closed = position.quantity == 0
    if closed:
        position.closed_at = fill.executed_at
        position.average_entry_price = Decimal(0)

    return ReductionResult(position=position, realized_pnl=realized, closed=closed)


def apply_fill(position: Position, fill: Fill) -> ReductionResult | Position:
    """Convenience dispatcher — returns a bare `Position` for BUY fills
    (nothing realized yet) or a `ReductionResult` for SELL fills (realized
    P&L + close flag included)."""
    if fill.side == OrderSide.BUY:
        return increase_position(position, fill)
    return reduce_position(position, fill)
