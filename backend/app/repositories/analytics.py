from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.analytics import PerformanceMetric, TestRun
from app.db.models.enums import TestRunType
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class TestRunRepository(BaseRepository[TestRun]):
    model = TestRun

    @retry_on_transient_db_error()
    async def list_for_strategy(
        self, strategy_id: uuid.UUID, run_type: TestRunType | None = None
    ) -> list[TestRun]:
        stmt = select(TestRun).where(TestRun.strategy_id == strategy_id)
        if run_type is not None:
            stmt = stmt.where(TestRun.run_type == run_type)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class PerformanceMetricRepository(BaseRepository[PerformanceMetric]):
    model = PerformanceMetric

    @retry_on_transient_db_error()
    async def list_for_trading_session(
        self, trading_session_id: uuid.UUID
    ) -> list[PerformanceMetric]:
        stmt = select(PerformanceMetric).where(
            PerformanceMetric.trading_session_id == trading_session_id
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    @retry_on_transient_db_error()
    async def list_for_test_run(self, test_run_id: uuid.UUID) -> list[PerformanceMetric]:
        stmt = select(PerformanceMetric).where(PerformanceMetric.test_run_id == test_run_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
