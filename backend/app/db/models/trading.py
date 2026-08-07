"""Orders, fills (trades), and positions — the core trading ledger."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, TimestampMixin, UUIDPKMixin
from app.db.models.enums import OrderSide, OrderStatus, OrderType, PositionStatus, TradingMode


class Order(UUIDPKMixin, TimestampMixin, Base):
    """Every order the platform has submitted, simulated or real.

    `client_order_id` is the idempotency key the Execution Engine (OMS) uses
    to safely retry submission without double-placing (ARCHITECTURE.md §11).
    """

    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("client_order_id", name="uq_orders_client_order_id"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("price IS NULL OR price > 0", name="price_positive_if_set"),
        CheckConstraint("stop_price IS NULL OR stop_price > 0", name="stop_price_positive_if_set"),
        CheckConstraint("filled_quantity >= 0", name="filled_quantity_non_negative"),
        CheckConstraint("filled_quantity <= quantity", name="filled_quantity_lte_quantity"),
    )

    exchange_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("exchange_accounts.id"), nullable=False, index=True
    )
    strategy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("strategies.id")
    )
    trading_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("trading_sessions.id")
    )
    market_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("markets.id"), nullable=False, index=True
    )
    mode: Mapped[TradingMode] = mapped_column(nullable=False, index=True)
    side: Mapped[OrderSide] = mapped_column(nullable=False)
    order_type: Mapped[OrderType] = mapped_column(nullable=False)
    status: Mapped[OrderStatus] = mapped_column(
        nullable=False, index=True, server_default=text(f"'{OrderStatus.PENDING.value}'")
    )
    quantity: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    price: Mapped[float | None] = mapped_column(Numeric(28, 10))
    stop_price: Mapped[float | None] = mapped_column(Numeric(28, 10))
    filled_quantity: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False, default=0)
    average_fill_price: Mapped[float | None] = mapped_column(Numeric(28, 10))
    client_order_id: Mapped[str] = mapped_column(String(100), nullable=False)
    exchange_order_id: Mapped[str | None] = mapped_column(String(100), index=True)
    submitted_at: Mapped[datetime | None]
    filled_at: Mapped[datetime | None]
    cancelled_at: Mapped[datetime | None]

    trades: Mapped[list[Trade]] = relationship(back_populates="order", cascade="all, delete-orphan")


class Trade(UUIDPKMixin, TimestampMixin, Base):
    """An individual fill event against an order (supports partial fills)."""

    __tablename__ = "trades"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("price > 0", name="price_positive"),
        CheckConstraint("fee >= 0", name="fee_non_negative"),
    )

    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True
    )
    quantity: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    price: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    fee: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False, default=0)
    fee_currency: Mapped[str | None] = mapped_column(String(20))
    executed_at: Mapped[datetime] = mapped_column(nullable=False, index=True)

    order: Mapped[Order] = relationship(back_populates="trades")


class Position(UUIDPKMixin, TimestampMixin, Base):
    """Current and historical position state per account + market."""

    __tablename__ = "positions"
    __table_args__ = (
        CheckConstraint("quantity >= 0", name="quantity_non_negative"),
        CheckConstraint("average_entry_price > 0", name="average_entry_price_positive"),
        CheckConstraint(
            "(status = 'closed') = (closed_at IS NOT NULL)", name="closed_at_matches_status"
        ),
    )

    exchange_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("exchange_accounts.id"), nullable=False, index=True
    )
    market_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("markets.id"), nullable=False, index=True
    )
    strategy_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("strategies.id")
    )
    mode: Mapped[TradingMode] = mapped_column(nullable=False, index=True)
    status: Mapped[PositionStatus] = mapped_column(
        nullable=False, index=True, server_default=text(f"'{PositionStatus.OPEN.value}'")
    )
    side: Mapped[OrderSide] = mapped_column(nullable=False)
    quantity: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    average_entry_price: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    realized_pnl: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False, default=0)
    unrealized_pnl: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False, default=0)
    opened_at: Mapped[datetime] = mapped_column(nullable=False)
    closed_at: Mapped[datetime | None]
