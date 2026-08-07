from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import Field, model_validator

from app.db.models.market_data import VALID_INTERVALS
from app.domain.schemas.common import ORMModel


class CandleCreate(ORMModel):
    market_id: uuid.UUID
    interval: str
    time: datetime
    open: Decimal = Field(gt=0)
    high: Decimal = Field(gt=0)
    low: Decimal = Field(gt=0)
    close: Decimal = Field(gt=0)
    volume: Decimal = Field(ge=0)
    quote_volume: Decimal | None = Field(default=None, ge=0)
    trade_count: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _validate(self) -> CandleCreate:
        if self.interval not in VALID_INTERVALS:
            raise ValueError(f"interval must be one of {VALID_INTERVALS}")
        if not (self.low <= self.open <= self.high and self.low <= self.close <= self.high):
            raise ValueError("OHLC values must satisfy low <= open,close <= high")
        return self


class CandleRead(ORMModel):
    market_id: uuid.UUID
    interval: str
    time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    quote_volume: Decimal | None
    trade_count: int | None


class OrderBookSnapshotCreate(ORMModel):
    market_id: uuid.UUID
    time: datetime
    sequence: int
    bids: list[list[Decimal]]
    asks: list[list[Decimal]]


class OrderBookSnapshotRead(ORMModel):
    market_id: uuid.UUID
    time: datetime
    sequence: int
    bids: list[list[Decimal]]
    asks: list[list[Decimal]]
