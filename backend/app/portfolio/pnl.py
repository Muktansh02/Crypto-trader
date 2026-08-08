"""P&L calculation helpers (task spec §"P&L Calculation"). Pure functions —
no state, no I/O. Every trading-relevant number the platform displays is
computed here or in `position_engine.py`, never trusted from the frontend
(task spec §"Frontend API Safety")."""

from __future__ import annotations

from decimal import Decimal

from app.domain.trading import OrderSide


def gross_pnl(
    *, side: OrderSide, entry_price: Decimal, exit_price: Decimal, quantity: Decimal
) -> Decimal:
    if side == OrderSide.BUY:
        return (exit_price - entry_price) * quantity
    return (entry_price - exit_price) * quantity


def net_pnl(*, gross: Decimal, fees: Decimal, slippage: Decimal) -> Decimal:
    return gross - fees - slippage


def return_pct(*, total_return: Decimal, initial_capital: Decimal) -> Decimal:
    if initial_capital <= 0:
        return Decimal(0)
    return (total_return / initial_capital) * Decimal(100)
