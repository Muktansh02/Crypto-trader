from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import Field

from app.domain.schemas.common import IDCreatedAtMixin, IDTimestampMixin, ORMModel


class WatchlistCreate(ORMModel):
    name: str = Field(min_length=1, max_length=100)


class WatchlistRead(IDTimestampMixin, ORMModel):
    user_id: uuid.UUID
    name: str


class WatchlistItemCreate(ORMModel):
    market_id: uuid.UUID
    sort_order: int = Field(default=0, ge=0, le=32767)


class WatchlistItemRead(IDCreatedAtMixin, ORMModel):
    watchlist_id: uuid.UUID
    market_id: uuid.UUID
    sort_order: int


class FavoriteCreate(ORMModel):
    market_id: uuid.UUID


class FavoriteRead(IDCreatedAtMixin, ORMModel):
    user_id: uuid.UUID
    market_id: uuid.UUID


class MarketAlertCreate(ORMModel):
    market_id: uuid.UUID
    condition_type: str = Field(min_length=1, max_length=50)
    threshold_value: Decimal
    comparison_operator: str | None = None
    is_active: bool = True


class MarketAlertRead(IDTimestampMixin, ORMModel):
    user_id: uuid.UUID
    market_id: uuid.UUID
    condition_type: str
    threshold_value: Decimal
    comparison_operator: str | None
    is_active: bool
    triggered_at: datetime | None
    last_triggered_value: Decimal | None
