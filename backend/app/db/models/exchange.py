"""Exchange accounts and their encrypted API credentials.

`exchange_name` is a plain indexed `varchar`, not a native enum — CoinDCX is
the only implementation today, but ARCHITECTURE.md §5/§20 requires adding an
exchange to be additive, and a new adapter must never require a schema
migration just to name itself.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ARRAY, Boolean, ForeignKey, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, TimestampMixin, UUIDPKMixin
from app.db.models.enums import TradingMode


class ExchangeAccount(UUIDPKMixin, TimestampMixin, Base):
    """A tradeable account belonging to a user, scoped to one exchange."""

    __tablename__ = "exchange_accounts"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "exchange_name",
            "display_name",
            name="uq_exchange_accounts_user_exchange_name",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False, index=True
    )
    exchange_name: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    default_mode: Mapped[TradingMode] = mapped_column(
        nullable=False, server_default=text(f"'{TradingMode.DEMO.value}'")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))

    user: Mapped[User] = relationship()  # noqa: F821
    credential: Mapped[ApiCredential | None] = relationship(
        back_populates="exchange_account", cascade="all, delete-orphan", uselist=False
    )
    wallets: Mapped[list[Wallet]] = relationship(cascade="all, delete-orphan")  # noqa: F821


class ApiCredential(UUIDPKMixin, TimestampMixin, Base):
    """Encrypted exchange API credentials — never stored as plaintext.

    `api_key_encrypted`/`api_secret_encrypted`/`passphrase_encrypted` are
    ciphertext produced by `app.core.security.CredentialCipher`; the database
    never sees, logs, or returns the plaintext (SECURITY.md §2).
    """

    __tablename__ = "api_credentials"
    __table_args__ = (
        UniqueConstraint("exchange_account_id", name="uq_api_credentials_exchange_account_id"),
    )

    exchange_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("exchange_accounts.id", ondelete="CASCADE"), nullable=False
    )
    exchange_name: Mapped[str] = mapped_column(String(50), nullable=False)
    api_key_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    api_secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    passphrase_encrypted: Mapped[str | None] = mapped_column(Text)
    encryption_key_version: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=text("'v1'")
    )
    scopes: Mapped[list[str] | None] = mapped_column(ARRAY(String(50)))
    rotated_at: Mapped[datetime | None]
    last_used_at: Mapped[datetime | None]

    exchange_account: Mapped[ExchangeAccount] = relationship(back_populates="credential")
