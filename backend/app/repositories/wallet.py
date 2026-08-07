from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.enums import WalletType
from app.db.models.wallet import Wallet
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class WalletRepository(BaseRepository[Wallet]):
    model = Wallet

    @retry_on_transient_db_error()
    async def get_by_account_type_currency(
        self, exchange_account_id: uuid.UUID, wallet_type: WalletType, currency: str
    ) -> Wallet | None:
        stmt = select(Wallet).where(
            Wallet.exchange_account_id == exchange_account_id,
            Wallet.wallet_type == wallet_type,
            Wallet.currency == currency,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
