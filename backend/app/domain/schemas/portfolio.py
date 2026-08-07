from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import Field

from app.db.models.enums import TradingMode
from app.domain.schemas.common import IDTimestampMixin, ORMModel


class PortfolioCreate(ORMModel):
    mode: TradingMode
    base_currency: str = Field(default="USDT", max_length=20)


class PortfolioRead(IDTimestampMixin, ORMModel):
    exchange_account_id: uuid.UUID
    mode: TradingMode
    base_currency: str
    total_equity: Decimal
    cash_balance: Decimal
    unrealized_pnl: Decimal
    realized_pnl: Decimal


class PortfolioAssetCreate(ORMModel):
    coin_id: uuid.UUID
    quantity: Decimal = Field(default=Decimal(0), ge=0)
    average_entry_price: Decimal | None = Field(default=None, gt=0)


class PortfolioAssetRead(IDTimestampMixin, ORMModel):
    portfolio_id: uuid.UUID
    coin_id: uuid.UUID
    quantity: Decimal
    average_entry_price: Decimal | None
