"""Secure API Credential Vault service.

Every credential field is envelope-encrypted before it touches the database
(`app.core.encryption.EnvelopeEncryptor`) and every mutation/read of secret
material is recorded in `credential_audit_log` (SECURITY.md §7).

Rotation creates a new versioned row and marks the old one `rotated`/inactive
rather than overwriting in place, so credential history is preserved for
audit (DATABASE.md `exchange_credentials`, this phase's "credential
versioning" requirement).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.encryption import EnvelopeEncryptor, VaultDecryptionError
from app.core.exceptions import ConflictError, NotFoundError, ValidationAppError
from app.core.logging import get_logger
from app.db.models.credential import ExchangeCredential
from app.domain.credential import CredentialAuditAction, CredentialStatus, SupportedExchange
from app.repositories.credential_repository import (
    CredentialAuditLogRepository,
    CredentialRepository,
)

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class DecryptedCredential:
    api_key: str
    api_secret: str
    api_passphrase: str | None


def mask_secret(value: str) -> str:
    if len(value) <= 4:
        return "*" * len(value)
    return f"{value[:2]}{'*' * (len(value) - 6)}{value[-4:]}"


class VaultService:
    """Secure retrieval/storage service for exchange API credentials.

    Adding a new exchange (Binance, Kraken, Coinbase, Bybit, OKX, ...) never
    changes this service — `SupportedExchange` is the only registry touched,
    and it holds no exchange-specific request/validation logic (that lives in
    each exchange's adapter, per ARCHITECTURE.md §5, when Phase 2 builds it).
    """

    def __init__(self, session: AsyncSession, encryptor: EnvelopeEncryptor) -> None:
        self._session = session
        self._encryptor = encryptor
        self._credentials = CredentialRepository(session)
        self._audit = CredentialAuditLogRepository(session)

    async def create(
        self,
        *,
        user_id: uuid.UUID,
        exchange_name: SupportedExchange,
        label: str,
        api_key: str,
        api_secret: str,
        api_passphrase: str | None,
        ip_address: str | None = None,
    ) -> ExchangeCredential:
        existing = await self._credentials.get_active(user_id, exchange_name.value, label)
        if existing is not None:
            raise ConflictError(
                f"An active '{label}' credential for {exchange_name.value} already exists. "
                "Rotate it instead of creating a duplicate."
            )

        credential = ExchangeCredential(
            user_id=user_id,
            exchange_name=exchange_name.value,
            label=label,
            api_key_ciphertext=self._encryptor.encrypt(api_key),
            api_secret_ciphertext=self._encryptor.encrypt(api_secret),
            api_passphrase_ciphertext=(
                self._encryptor.encrypt(api_passphrase) if api_passphrase else None
            ),
            masked_api_key=mask_secret(api_key),
            version=1,
            status=CredentialStatus.ACTIVE.value,
            is_active=True,
        )
        self._credentials.add(credential)
        await self._credentials.flush()

        self._audit.record(
            credential_id=credential.id,
            actor_user_id=user_id,
            action=CredentialAuditAction.CREATED.value,
            ip_address=ip_address,
            metadata={"exchange_name": exchange_name.value, "label": label},
        )
        await self._session.commit()
        logger.info("credential_created", user_id=str(user_id), exchange=exchange_name.value)
        return credential

    async def list_for_user(self, user_id: uuid.UUID) -> list[ExchangeCredential]:
        return await self._credentials.list_for_user(user_id)

    async def get_masked(self, user_id: uuid.UUID, credential_id: uuid.UUID) -> ExchangeCredential:
        credential = await self._credentials.get_by_id(credential_id, user_id)
        if credential is None:
            raise NotFoundError("Credential not found.")
        return credential

    async def decrypt_for_use(
        self, user_id: uuid.UUID, credential_id: uuid.UUID, *, ip_address: str | None = None
    ) -> DecryptedCredential:
        """Secure retrieval for internal use (future exchange adapters only —
        never returned by an API response). Every access is audit-logged.
        """
        credential = await self._credentials.get_by_id(credential_id, user_id)
        if credential is None:
            raise NotFoundError("Credential not found.")
        if not credential.is_active:
            raise ValidationAppError("Credential is not active.")

        try:
            decrypted = DecryptedCredential(
                api_key=self._encryptor.decrypt(credential.api_key_ciphertext),
                api_secret=self._encryptor.decrypt(credential.api_secret_ciphertext),
                api_passphrase=(
                    self._encryptor.decrypt(credential.api_passphrase_ciphertext)
                    if credential.api_passphrase_ciphertext
                    else None
                ),
            )
        except VaultDecryptionError:
            logger.error("credential_decryption_failed", credential_id=str(credential_id))
            raise

        self._audit.record(
            credential_id=credential.id,
            actor_user_id=user_id,
            action=CredentialAuditAction.ACCESSED.value,
            ip_address=ip_address,
        )
        await self._session.commit()
        return decrypted

    async def rotate(
        self,
        *,
        user_id: uuid.UUID,
        credential_id: uuid.UUID,
        api_key: str,
        api_secret: str,
        api_passphrase: str | None,
        ip_address: str | None = None,
    ) -> ExchangeCredential:
        old = await self._credentials.get_by_id(credential_id, user_id)
        if old is None:
            raise NotFoundError("Credential not found.")
        if not old.is_active:
            raise ValidationAppError("Cannot rotate an inactive credential.")

        new_credential = ExchangeCredential(
            user_id=user_id,
            exchange_name=old.exchange_name,
            label=old.label,
            api_key_ciphertext=self._encryptor.encrypt(api_key),
            api_secret_ciphertext=self._encryptor.encrypt(api_secret),
            api_passphrase_ciphertext=(
                self._encryptor.encrypt(api_passphrase) if api_passphrase else None
            ),
            masked_api_key=mask_secret(api_key),
            version=old.version + 1,
            status=CredentialStatus.ACTIVE.value,
            is_active=True,
        )

        old.status = CredentialStatus.ROTATED.value
        old.is_active = False
        old.rotated_at = datetime.now(UTC)

        self._credentials.add(new_credential)
        await self._credentials.flush()
        old.superseded_by_id = new_credential.id

        self._audit.record(
            credential_id=old.id,
            actor_user_id=user_id,
            action=CredentialAuditAction.ROTATED.value,
            ip_address=ip_address,
            metadata={"superseded_by": str(new_credential.id)},
        )
        self._audit.record(
            credential_id=new_credential.id,
            actor_user_id=user_id,
            action=CredentialAuditAction.CREATED.value,
            ip_address=ip_address,
            metadata={"rotated_from": str(old.id), "version": new_credential.version},
        )
        await self._session.commit()
        logger.info("credential_rotated", user_id=str(user_id), credential_id=str(credential_id))
        return new_credential

    async def revoke(
        self, *, user_id: uuid.UUID, credential_id: uuid.UUID, ip_address: str | None = None
    ) -> None:
        credential = await self._credentials.get_by_id(credential_id, user_id)
        if credential is None:
            raise NotFoundError("Credential not found.")

        credential.status = CredentialStatus.REVOKED.value
        credential.is_active = False

        self._audit.record(
            credential_id=credential.id,
            actor_user_id=user_id,
            action=CredentialAuditAction.REVOKED.value,
            ip_address=ip_address,
        )
        await self._session.commit()
        logger.info("credential_revoked", user_id=str(user_id), credential_id=str(credential_id))

    async def mark_validation_result(
        self,
        *,
        user_id: uuid.UUID,
        credential_id: uuid.UUID,
        valid: bool,
        ip_address: str | None = None,
    ) -> None:
        """Record the outcome of a credential-validation check.

        Actual exchange connectivity validation (calling CoinDCX/Binance/etc.
        to confirm the key works) is implemented per-adapter in Phase 2 —
        this method only persists the result via the stable interface so the
        vault's audit trail is complete regardless of which exchange adapter
        performed the check.
        """
        credential = await self._credentials.get_by_id(credential_id, user_id)
        if credential is None:
            raise NotFoundError("Credential not found.")

        credential.last_validated_at = datetime.now(UTC)
        credential.last_validation_ok = valid

        self._audit.record(
            credential_id=credential.id,
            actor_user_id=user_id,
            action=(
                CredentialAuditAction.VALIDATED.value
                if valid
                else CredentialAuditAction.VALIDATION_FAILED.value
            ),
            ip_address=ip_address,
        )
        await self._session.commit()
