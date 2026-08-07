"""Watchlists, favorites, and price/condition alerts on markets."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Numeric, SmallInteger, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, CreatedAtMixin, TimestampMixin, UUIDPKMixin


class Watchlist(UUIDPKMixin, TimestampMixin, Base):
    """A named, user-curated list of markets — distinct from `Favorite`
    (a single unnamed "pinned" set) because a user may keep several
    purpose-built lists (e.g. "majors", "high-volatility").
    """

    __tablename__ = "watchlists"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_watchlists_user_name"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)

    items: Mapped[list[WatchlistItem]] = relationship(
        back_populates="watchlist", cascade="all, delete-orphan"
    )


class WatchlistItem(UUIDPKMixin, CreatedAtMixin, Base):
    __tablename__ = "watchlist_items"
    __table_args__ = (
        UniqueConstraint("watchlist_id", "market_id", name="uq_watchlist_items_watchlist_market"),
    )

    watchlist_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("watchlists.id", ondelete="CASCADE"), nullable=False
    )
    market_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("markets.id"), nullable=False
    )
    sort_order: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("0"))

    watchlist: Mapped[Watchlist] = relationship(back_populates="items")


class Favorite(UUIDPKMixin, CreatedAtMixin, Base):
    """A single quick-pin per user+market — see `Watchlist` for named, multi-item lists."""

    __tablename__ = "favorites"
    __table_args__ = (UniqueConstraint("user_id", "market_id", name="uq_favorites_user_market"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    market_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("markets.id"), nullable=False
    )


class MarketAlert(UUIDPKMixin, TimestampMixin, Base):
    """A user-defined condition (price/volume threshold) on a market.

    `condition_type` is an indexed `varchar`, not a native enum, so new
    condition types are a data change (matches `RiskRule.rule_type` reasoning).
    """

    __tablename__ = "market_alerts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    market_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("markets.id"), nullable=False, index=True
    )
    condition_type: Mapped[str] = mapped_column(String(50), nullable=False)
    threshold_value: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    comparison_operator: Mapped[str | None] = mapped_column(String(2))
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true"), index=True
    )
    triggered_at: Mapped[datetime | None]
    last_triggered_value: Mapped[float | None] = mapped_column(Numeric(28, 10))
