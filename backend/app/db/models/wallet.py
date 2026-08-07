"""Demo Wallet and Live Wallet — modeled as one physical table.

See DECISIONS.md ADR-010: both are the same shape (balances per currency
scoped to an exchange account) and differ only by `wallet_type`, so they are
unified into a single `wallets` table rather than duplicated schema —
consistent with ADR-002's "same pipeline, different execution target"
philosophy. Application code queries `wallet_type = 'demo' | 'live'`.
"""

from __future__ import annotations

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, TimestampMixin, UUIDPKMixin
from app.db.models.enums import WalletType


class Wallet(UUIDPKMixin, TimestampMixin, Base):
    __tablename__ = "wallets"
    __table_args__ = (
        UniqueConstraint(
            "exchange_account_id",
            "wallet_type",
            "currency",
            name="uq_wallets_account_type_currency",
        ),
        CheckConstraint("available_balance >= 0", name="available_balance_non_negative"),
        CheckConstraint("locked_balance >= 0", name="locked_balance_non_negative"),
    )

    exchange_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("exchange_accounts.id", ondelete="CASCADE"), nullable=False
    )
    wallet_type: Mapped[WalletType] = mapped_column(nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(20), nullable=False)
    available_balance: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False, default=0)
    locked_balance: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False, default=0)

    exchange_account: Mapped[ExchangeAccount] = relationship(back_populates="wallets")  # noqa: F821
