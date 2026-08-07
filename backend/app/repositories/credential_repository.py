"""Persistence for the Secure API Credential Vault and its audit trail."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.credential import CredentialAuditLog, ExchangeCredential


class CredentialRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add(self, credential: ExchangeCredential) -> None:
        self._session.add(credential)

    async def get_by_id(
        self, credential_id: uuid.UUID, user_id: uuid.UUID
    ) -> ExchangeCredential | None:
        result = await self._session.execute(
            select(ExchangeCredential).where(
                ExchangeCredential.id == credential_id, ExchangeCredential.user_id == user_id
            )
        )
        return result.scalar_one_or_none()

    async def get_active(
        self, user_id: uuid.UUID, exchange_name: str, label: str = "default"
    ) -> ExchangeCredential | None:
        result = await self._session.execute(
            select(ExchangeCredential).where(
                ExchangeCredential.user_id == user_id,
                ExchangeCredential.exchange_name == exchange_name,
                ExchangeCredential.label == label,
                ExchangeCredential.is_active.is_(True),
            )
        )
        return result.scalar_one_or_none()

    async def list_for_user(self, user_id: uuid.UUID) -> list[ExchangeCredential]:
        result = await self._session.execute(
            select(ExchangeCredential)
            .where(ExchangeCredential.user_id == user_id, ExchangeCredential.is_active.is_(True))
            .order_by(ExchangeCredential.created_at.desc())
        )
        return list(result.scalars().all())

    async def flush(self) -> None:
        await self._session.flush()


class CredentialAuditLogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def record(
        self,
        *,
        credential_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        action: str,
        ip_address: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self._session.add(
            CredentialAuditLog(
                credential_id=credential_id,
                actor_user_id=actor_user_id,
                action=action,
                ip_address=ip_address,
                metadata_json=metadata,
                created_at=datetime.now(UTC),
            )
        )

    async def list_for_credential(self, credential_id: uuid.UUID) -> list[CredentialAuditLog]:
        result = await self._session.execute(
            select(CredentialAuditLog)
            .where(CredentialAuditLog.credential_id == credential_id)
            .order_by(CredentialAuditLog.created_at.desc())
        )
        return list(result.scalars().all())
