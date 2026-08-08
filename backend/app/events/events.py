"""Event payload types. All frozen/immutable — an event is a fact that
happened, never mutated after creation."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.trading import Fill, Order, Position, new_id, utcnow


class DomainEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: str = Field(default_factory=new_id)
    occurred_at: dt.datetime = Field(default_factory=utcnow)


class MarketDataEvent(DomainEvent):
    symbol: str
    price: Decimal
    source: str = "unknown"


class SignalEvent(DomainEvent):
    signal_id: str
    strategy_id: str
    symbol: str
    action: str


class OrderCreatedEvent(DomainEvent):
    order: Order


class OrderFilledEvent(DomainEvent):
    order: Order
    fill: Fill


class OrderCancelledEvent(DomainEvent):
    order: Order
    reason: str = ""


class PositionUpdatedEvent(DomainEvent):
    position: Position


class PortfolioUpdatedEvent(DomainEvent):
    account_id: str
    portfolio_value: Decimal
    cash_value: Decimal


class TradeClosedEvent(DomainEvent):
    account_id: str | None = None
    backtest_id: str | None = None
    trade_id: str
    net_pnl: Decimal


class BacktestCompletedEvent(DomainEvent):
    backtest_id: str
    status: str
    final_capital: Decimal
