"""Account connectivity service — read-only account info/balance
synchronization, connection verification, and encrypted credential
lifecycle (task spec §"Account Connectivity" / §"CoinDCX Authentication").

Explicitly does NOT implement create/cancel/modify order, withdrawal,
transfer, or any money-moving operation — see app/exchanges/base.py for the
architectural boundary this service sits behind.
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.security import mask_secret
from app.db import repository as repo
from app.db.models import Account, ExchangeCredential, User
from app.domain.errors import AuthenticationError, ExchangeError
from app.domain.exchange import ExchangeAccount, ExchangeBalance, ExchangeConnectionStatus
from app.exchanges.coindcx.provider import CoinDCXProvider
from app.services.credential_vault import (
    CredentialVault,
    DecryptedCredentials,
    EncryptedCredentials,
)

logger = get_logger(__name__)

EXCHANGE_NAME = "coindcx"


class AccountConnectResult:
    __slots__ = ("account_id", "masked_api_key")

    def __init__(self, account_id: uuid.UUID, masked_api_key: str):
        self.account_id = account_id
        self.masked_api_key = masked_api_key


class AccountSyncService:
    def __init__(self, settings: Settings, vault: CredentialVault):
        self._settings = settings
        self._vault = vault

    async def _get_or_create_account(self, db: AsyncSession, user: User) -> Account:
        result = await db.execute(
            select(Account).where(
                Account.user_id == user.id, Account.exchange_name == EXCHANGE_NAME
            )
        )
        account = result.scalar_one_or_none()
        if account is None:
            account = Account(
                id=uuid.uuid4(),
                user_id=user.id,
                exchange_name=EXCHANGE_NAME,
                display_name="CoinDCX",
            )
            db.add(account)
            await db.flush()
        return account

    async def connect(
        self, db: AsyncSession, user: User, api_key: str, api_secret: str
    ) -> AccountConnectResult:
        # Verify BEFORE persisting — never store credentials CoinDCX rejects.
        provider = CoinDCXProvider(self._settings, api_key=api_key, api_secret=api_secret)
        try:
            await provider.get_account_info()
        except ExchangeError as exc:
            await repo.record_connection_event(db, EXCHANGE_NAME, "connect_failed", detail=str(exc))
            await db.commit()
            raise
        finally:
            await provider.aclose()

        account = await self._get_or_create_account(db, user)
        encrypted: EncryptedCredentials = self._vault.encrypt_credentials(api_key, api_secret)

        result = await db.execute(
            select(ExchangeCredential).where(ExchangeCredential.account_id == account.id)
        )
        existing = result.scalar_one_or_none()
        if existing is None:
            db.add(
                ExchangeCredential(
                    id=uuid.uuid4(),
                    account_id=account.id,
                    exchange_name=EXCHANGE_NAME,
                    encrypted_api_key=encrypted.encrypted_api_key,
                    encrypted_api_secret=encrypted.encrypted_api_secret,
                    wrapped_data_key=encrypted.wrapped_data_key,
                    encryption_key_id=encrypted.encryption_key_id,
                )
            )
        else:
            existing.encrypted_api_key = encrypted.encrypted_api_key
            existing.encrypted_api_secret = encrypted.encrypted_api_secret
            existing.wrapped_data_key = encrypted.wrapped_data_key
            existing.encryption_key_id = encrypted.encryption_key_id
            existing.rotated_at = dt.datetime.now(dt.UTC)

        await repo.record_connection_event(
            db, EXCHANGE_NAME, "connected", detail=f"account={account.id}"
        )
        await db.commit()
        return AccountConnectResult(account_id=account.id, masked_api_key=mask_secret(api_key))

    async def disconnect(self, db: AsyncSession, user: User) -> bool:
        account = await self._get_or_create_account(db, user)
        result = await db.execute(
            select(ExchangeCredential).where(ExchangeCredential.account_id == account.id)
        )
        existing = result.scalar_one_or_none()
        if existing is None:
            return False
        await db.delete(existing)
        await repo.record_connection_event(
            db, EXCHANGE_NAME, "disconnected", detail=f"account={account.id}"
        )
        await db.commit()
        return True

    async def _load_credentials(self, db: AsyncSession, user: User) -> DecryptedCredentials | None:
        account = await self._get_or_create_account(db, user)
        result = await db.execute(
            select(ExchangeCredential).where(ExchangeCredential.account_id == account.id)
        )
        row = result.scalar_one_or_none()
        if row is None:
            return None
        encrypted = EncryptedCredentials(
            encrypted_api_key=row.encrypted_api_key,
            encrypted_api_secret=row.encrypted_api_secret,
            wrapped_data_key=row.wrapped_data_key,
            encryption_key_id=row.encryption_key_id,
        )
        return self._vault.decrypt_credentials(encrypted)

    async def verify(self, db: AsyncSession, user: User) -> bool:
        creds = await self._load_credentials(db, user)
        if creds is None:
            raise AuthenticationError(
                "no CoinDCX credentials connected for this account", exchange=EXCHANGE_NAME
            )
        provider = CoinDCXProvider(
            self._settings, api_key=creds.api_key, api_secret=creds.api_secret
        )
        try:
            await provider.get_account_info()
            await repo.record_connection_event(db, EXCHANGE_NAME, "verified")
            await db.commit()
            return True
        except ExchangeError as exc:
            await repo.record_connection_event(db, EXCHANGE_NAME, "verify_failed", detail=str(exc))
            await db.commit()
            raise
        finally:
            await provider.aclose()

    async def get_account_data(
        self, db: AsyncSession, user: User
    ) -> tuple[ExchangeAccount, list[ExchangeBalance]]:
        creds = await self._load_credentials(db, user)
        if creds is None:
            raise AuthenticationError(
                "no CoinDCX credentials connected for this account", exchange=EXCHANGE_NAME
            )
        provider = CoinDCXProvider(
            self._settings, api_key=creds.api_key, api_secret=creds.api_secret
        )
        try:
            account = await provider.get_account_info()
            balances = await provider.get_balances()
            return account, balances
        finally:
            await provider.aclose()

    async def get_connection_status(self, db: AsyncSession, user: User) -> ExchangeConnectionStatus:
        creds = await self._load_credentials(db, user)
        if creds is None:
            return ExchangeConnectionStatus(exchange=EXCHANGE_NAME, authenticated=False)
        provider = CoinDCXProvider(
            self._settings, api_key=creds.api_key, api_secret=creds.api_secret
        )
        try:
            await provider.get_account_info()
        except ExchangeError:
            pass  # status below reflects the failure either way
        finally:
            status = await provider.get_connection_status()
            await provider.aclose()
        return status
