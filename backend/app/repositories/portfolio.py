from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.enums import TradingMode
from app.db.models.portfolio import Portfolio, PortfolioAsset
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class PortfolioRepository(BaseRepository[Portfolio]):
    model = Portfolio

    @retry_on_transient_db_error()
    async def get_by_account_mode(
        self, exchange_account_id: uuid.UUID, mode: TradingMode
    ) -> Portfolio | None:
        stmt = select(Portfolio).where(
            Portfolio.exchange_account_id == exchange_account_id, Portfolio.mode == mode
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()


class PortfolioAssetRepository(BaseRepository[PortfolioAsset]):
    model = PortfolioAsset

    @retry_on_transient_db_error()
    async def list_for_portfolio(self, portfolio_id: uuid.UUID) -> list[PortfolioAsset]:
        stmt = select(PortfolioAsset).where(PortfolioAsset.portfolio_id == portfolio_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
