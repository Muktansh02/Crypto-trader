from __future__ import annotations

import uuid
from decimal import Decimal

from pydantic import Field, field_validator

from app.domain.schemas.common import IDTimestampMixin, ORMModel


class CoinCreate(ORMModel):
    symbol: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=100)
    decimals: int = Field(default=8, ge=0, le=18)

    @field_validator("symbol")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.upper()


class CoinRead(IDTimestampMixin, ORMModel):
    symbol: str
    name: str
    decimals: int
    is_active: bool


class MarketCreate(ORMModel):
    exchange_name: str = Field(min_length=1, max_length=50)
    symbol: str = Field(min_length=1, max_length=40)
    base_coin_id: uuid.UUID
    quote_coin_id: uuid.UUID
    price_precision: int = Field(ge=0)
    quantity_precision: int = Field(ge=0)
    min_order_size: Decimal = Field(gt=0)
    max_order_size: Decimal | None = Field(default=None, gt=0)
    min_notional: Decimal | None = Field(default=None, gt=0)


class MarketRead(IDTimestampMixin, ORMModel):
    exchange_name: str
    symbol: str
    base_coin_id: uuid.UUID
    quote_coin_id: uuid.UUID
    status: str
    price_precision: int
    quantity_precision: int
    min_order_size: Decimal
    max_order_size: Decimal | None
    min_notional: Decimal | None
