from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.exchange import ApiCredential, ExchangeAccount
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class ExchangeAccountRepository(BaseRepository[ExchangeAccount]):
    model = ExchangeAccount

    @retry_on_transient_db_error()
    async def list_for_user(self, user_id: uuid.UUID) -> list[ExchangeAccount]:
        stmt = select(ExchangeAccount).where(ExchangeAccount.user_id == user_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class ApiCredentialRepository(BaseRepository[ApiCredential]):
    model = ApiCredential

    @retry_on_transient_db_error()
    async def get_by_exchange_account(self, exchange_account_id: uuid.UUID) -> ApiCredential | None:
        stmt = select(ApiCredential).where(ApiCredential.exchange_account_id == exchange_account_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
