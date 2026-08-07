from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import Field, model_validator

from app.db.models.enums import OrderSide, OrderStatus, OrderType, PositionStatus, TradingMode
from app.domain.schemas.common import IDTimestampMixin, ORMModel


class OrderCreate(ORMModel):
    market_id: uuid.UUID
    mode: TradingMode
    side: OrderSide
    order_type: OrderType
    quantity: Decimal = Field(gt=0)
    price: Decimal | None = Field(default=None, gt=0)
    stop_price: Decimal | None = Field(default=None, gt=0)
    client_order_id: str = Field(min_length=1, max_length=100)
    strategy_id: uuid.UUID | None = None
    trading_session_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _validate(self) -> OrderCreate:
        if self.order_type in (OrderType.LIMIT, OrderType.STOP_LIMIT) and self.price is None:
            raise ValueError(f"{self.order_type.value} orders require a price")
        if (
            self.order_type in (OrderType.STOP_LOSS, OrderType.STOP_LIMIT)
            and self.stop_price is None
        ):
            raise ValueError(f"{self.order_type.value} orders require a stop_price")
        return self


class OrderRead(IDTimestampMixin, ORMModel):
    exchange_account_id: uuid.UUID
    strategy_id: uuid.UUID | None
    trading_session_id: uuid.UUID | None
    market_id: uuid.UUID
    mode: TradingMode
    side: OrderSide
    order_type: OrderType
    status: OrderStatus
    quantity: Decimal
    price: Decimal | None
    stop_price: Decimal | None
    filled_quantity: Decimal
    average_fill_price: Decimal | None
    client_order_id: str
    exchange_order_id: str | None
    submitted_at: datetime | None
    filled_at: datetime | None
    cancelled_at: datetime | None


class TradeCreate(ORMModel):
    order_id: uuid.UUID
    quantity: Decimal = Field(gt=0)
    price: Decimal = Field(gt=0)
    fee: Decimal = Field(default=Decimal(0), ge=0)
    fee_currency: str | None = Field(default=None, max_length=20)
    executed_at: datetime


class TradeRead(IDTimestampMixin, ORMModel):
    order_id: uuid.UUID
    quantity: Decimal
    price: Decimal
    fee: Decimal
    fee_currency: str | None
    executed_at: datetime


class PositionRead(IDTimestampMixin, ORMModel):
    exchange_account_id: uuid.UUID
    market_id: uuid.UUID
    strategy_id: uuid.UUID | None
    mode: TradingMode
    status: PositionStatus
    side: OrderSide
    quantity: Decimal
    average_entry_price: Decimal
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    opened_at: datetime
    closed_at: datetime | None
