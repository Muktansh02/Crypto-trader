from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.enums import TradingMode
from app.db.models.risk import RiskProfile, RiskRule
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class RiskProfileRepository(BaseRepository[RiskProfile]):
    model = RiskProfile

    @retry_on_transient_db_error()
    async def get_by_strategy_mode(
        self, strategy_id: uuid.UUID, mode: TradingMode
    ) -> RiskProfile | None:
        stmt = select(RiskProfile).where(
            RiskProfile.strategy_id == strategy_id, RiskProfile.mode == mode
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()


class RiskRuleRepository(BaseRepository[RiskRule]):
    model = RiskRule

    @retry_on_transient_db_error()
    async def list_enabled_for_profile(self, risk_profile_id: uuid.UUID) -> list[RiskRule]:
        stmt = (
            select(RiskRule)
            .where(RiskRule.risk_profile_id == risk_profile_id, RiskRule.is_enabled.is_(True))
            .order_by(RiskRule.priority)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
