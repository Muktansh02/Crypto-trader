from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.ai import AIAnalysis, ForecastResult
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class ForecastResultRepository(BaseRepository[ForecastResult]):
    model = ForecastResult

    @retry_on_transient_db_error()
    async def latest_for_market(self, market_id: uuid.UUID, horizon: str) -> ForecastResult | None:
        stmt = (
            select(ForecastResult)
            .where(ForecastResult.market_id == market_id, ForecastResult.horizon == horizon)
            .order_by(ForecastResult.predicted_at.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()


class AIAnalysisRepository(BaseRepository[AIAnalysis]):
    model = AIAnalysis

    @retry_on_transient_db_error()
    async def get_by_prompt_hash(self, prompt_hash: str) -> AIAnalysis | None:
        """Cache lookup — avoids a redundant Claude call for an identical
        prompt (ARCHITECTURE.md §9.4)."""
        stmt = (
            select(AIAnalysis)
            .where(AIAnalysis.prompt_hash == prompt_hash)
            .order_by(AIAnalysis.requested_at.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
