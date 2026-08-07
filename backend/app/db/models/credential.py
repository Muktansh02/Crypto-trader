"""Secure API Credential Vault storage — extends DATABASE.md's
`exchange_credentials` design with versioning, rotation, and a dedicated
audit trail (`credential_audit_log`).

Ciphertext columns hold envelope-encrypted blobs produced by
`app.core.encryption.EnvelopeEncryptor` — plaintext never reaches this layer.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.domain.credential import CredentialStatus

_JSONType = JSON().with_variant(JSONB(), "postgresql")


class ExchangeCredential(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "exchange_credentials"
    __table_args__ = (
        # Uniqueness applies only among *active* credentials — rotation
        # deliberately keeps the superseded row (same user/exchange/label)
        # around, inactive, for audit history (DATABASE.md `exchange_credentials`
        # versioning requirement).
        Index(
            "uq_credential_active_user_exchange_label",
            "user_id",
            "exchange_name",
            "label",
            unique=True,
            postgresql_where=text("is_active = true"),
            sqlite_where=text("is_active = 1"),
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    exchange_name: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(100), default="default", server_default="default")

    api_key_ciphertext: Mapped[str] = mapped_column(String, nullable=False)
    api_secret_ciphertext: Mapped[str] = mapped_column(String, nullable=False)
    api_passphrase_ciphertext: Mapped[str | None] = mapped_column(String, nullable=True)

    # Non-sensitive masked preview (e.g. "ab********1234"), computed once at
    # write time so listing credentials never requires decrypting the vault.
    masked_api_key: Mapped[str] = mapped_column(String(64), nullable=False)

    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    status: Mapped[str] = mapped_column(
        String(16),
        default=CredentialStatus.ACTIVE.value,
        server_default=CredentialStatus.ACTIVE.value,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    rotated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_validated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_validation_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    superseded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("exchange_credentials.id", ondelete="SET NULL"), nullable=True
    )

    audit_entries: Mapped[list[CredentialAuditLog]] = relationship(
        back_populates="credential", cascade="all, delete-orphan"
    )


class CredentialAuditLog(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "credential_audit_log"

    credential_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("exchange_credentials.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(_JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    credential: Mapped[ExchangeCredential] = relationship(back_populates="audit_entries")
