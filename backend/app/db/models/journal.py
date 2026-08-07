"""Manual trade journal — a user's own notes/annotations on their trading."""

from __future__ import annotations

import uuid

from sqlalchemy import ARRAY, CheckConstraint, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, TimestampMixin, UUIDPKMixin

VALID_SENTIMENTS = ("positive", "neutral", "negative")


class TradeJournalEntry(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "trade_journal_entries"
    __table_args__ = (
        CheckConstraint(
            f"sentiment IS NULL OR sentiment IN {VALID_SENTIMENTS}", name="sentiment_valid_value"
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("orders.id"))
    trade_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("trades.id"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str] | None] = mapped_column(ARRAY(String(50)))
    sentiment: Mapped[str | None] = mapped_column(String(20))
