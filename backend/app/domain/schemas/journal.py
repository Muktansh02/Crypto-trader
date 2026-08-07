from __future__ import annotations

import uuid

from pydantic import Field, field_validator

from app.db.models.journal import VALID_SENTIMENTS
from app.domain.schemas.common import IDTimestampMixin, ORMModel


class TradeJournalEntryCreate(ORMModel):
    order_id: uuid.UUID | None = None
    trade_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    notes: str | None = None
    tags: list[str] | None = None
    sentiment: str | None = None

    @field_validator("sentiment")
    @classmethod
    def _valid_sentiment(cls, value: str | None) -> str | None:
        if value is not None and value not in VALID_SENTIMENTS:
            raise ValueError(f"sentiment must be one of {VALID_SENTIMENTS}")
        return value


class TradeJournalEntryRead(IDTimestampMixin, ORMModel):
    user_id: uuid.UUID
    order_id: uuid.UUID | None
    trade_id: uuid.UUID | None
    title: str
    notes: str | None
    tags: list[str] | None
    sentiment: str | None
