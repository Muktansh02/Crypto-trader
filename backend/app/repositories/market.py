from __future__ import annotations

from sqlalchemy import select

from app.db.models.market import Coin, Market
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class CoinRepository(BaseRepository[Coin]):
    model = Coin

    @retry_on_transient_db_error()
    async def get_by_symbol(self, symbol: str) -> Coin | None:
        stmt = select(Coin).where(Coin.symbol == symbol.upper())
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()


class MarketRepository(BaseRepository[Market]):
    model = Market

    @retry_on_transient_db_error()
    async def get_by_exchange_symbol(self, exchange_name: str, symbol: str) -> Market | None:
        stmt = select(Market).where(Market.exchange_name == exchange_name, Market.symbol == symbol)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
