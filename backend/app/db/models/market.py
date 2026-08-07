"""Reference data: coins (assets) and markets (tradeable pairs)."""

from __future__ import annotations

import uuid

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Numeric,
    SmallInteger,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, TimestampMixin, UUIDPKMixin


class Coin(UUIDPKMixin, TimestampMixin, Base):
    """A tradeable asset (e.g. BTC, ETH, USDT), independent of any exchange."""

    __tablename__ = "coins"
    __table_args__ = (CheckConstraint("decimals BETWEEN 0 AND 18", name="decimals_valid_range"),)

    symbol: Mapped[str] = mapped_column(String(20), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    decimals: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("8"))
    is_active: Mapped[bool] = mapped_column(nullable=False, server_default=text("true"))


class Market(UUIDPKMixin, TimestampMixin, Base):
    """A tradeable pair on a specific exchange (e.g. CoinDCX BTCUSDT)."""

    __tablename__ = "markets"
    __table_args__ = (
        UniqueConstraint("exchange_name", "symbol", name="uq_markets_exchange_symbol"),
        CheckConstraint("price_precision >= 0", name="price_precision_non_negative"),
        CheckConstraint("quantity_precision >= 0", name="quantity_precision_non_negative"),
        CheckConstraint("min_order_size > 0", name="min_order_size_positive"),
        CheckConstraint("status IN ('active', 'halted', 'delisted')", name="status_valid_value"),
    )

    exchange_name: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    symbol: Mapped[str] = mapped_column(String(40), nullable=False)
    base_coin_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("coins.id"), nullable=False
    )
    quote_coin_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("coins.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default=text("'active'"))
    price_precision: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    quantity_precision: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    min_order_size: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    max_order_size: Mapped[float | None] = mapped_column(Numeric(28, 10))
    min_notional: Mapped[float | None] = mapped_column(Numeric(28, 10))

    base_coin: Mapped[Coin] = relationship(foreign_keys=[base_coin_id])
    quote_coin: Mapped[Coin] = relationship(foreign_keys=[quote_coin_id])
