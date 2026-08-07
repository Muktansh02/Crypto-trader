"""Portfolio (per exchange account + mode) and its constituent asset holdings."""

from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, TimestampMixin, UUIDPKMixin
from app.db.models.enums import TradingMode


class Portfolio(UUIDPKMixin, TimestampMixin, Base):
    """Aggregate holdings/PnL for one exchange account, in one mode.

    Strategy-level attribution lives on `Order`/`Position`/`TradingSession`
    (each carries its own `strategy_id`), not here — a portfolio is the
    account-level rollup for a mode, not a per-strategy sub-ledger.
    """

    __tablename__ = "portfolios"
    __table_args__ = (
        UniqueConstraint("exchange_account_id", "mode", name="uq_portfolios_account_mode"),
    )

    exchange_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("exchange_accounts.id", ondelete="CASCADE"), nullable=False
    )
    mode: Mapped[TradingMode] = mapped_column(nullable=False, index=True)
    base_currency: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'USDT'")
    )
    total_equity: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False, default=0)
    cash_balance: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False, default=0)
    unrealized_pnl: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False, default=0)
    realized_pnl: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False, default=0)

    assets: Mapped[list[PortfolioAsset]] = relationship(
        back_populates="portfolio", cascade="all, delete-orphan"
    )


class PortfolioAsset(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "portfolio_assets"
    __table_args__ = (
        UniqueConstraint("portfolio_id", "coin_id", name="uq_portfolio_assets_portfolio_coin"),
        CheckConstraint("quantity >= 0", name="quantity_non_negative"),
    )

    portfolio_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False
    )
    coin_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("coins.id"), nullable=False
    )
    quantity: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False, default=0)
    average_entry_price: Mapped[float | None] = mapped_column(Numeric(28, 10))

    portfolio: Mapped[Portfolio] = relationship(back_populates="assets")
