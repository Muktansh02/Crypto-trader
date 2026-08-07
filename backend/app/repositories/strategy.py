from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.strategy import Strategy, StrategyParameter
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class StrategyRepository(BaseRepository[Strategy]):
    model = Strategy

    @retry_on_transient_db_error()
    async def list_for_owner(self, owner_id: uuid.UUID) -> list[Strategy]:
        stmt = select(Strategy).where(Strategy.owner_id == owner_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class StrategyParameterRepository(BaseRepository[StrategyParameter]):
    model = StrategyParameter

    @retry_on_transient_db_error()
    async def get_active_params(self, strategy_id: uuid.UUID) -> list[StrategyParameter]:
        stmt = select(StrategyParameter).where(
            StrategyParameter.strategy_id == strategy_id, StrategyParameter.is_active.is_(True)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
