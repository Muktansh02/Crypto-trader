from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.enums import TradingSessionStatus
from app.db.models.session import ExecutionLog, TradingSession
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class TradingSessionRepository(BaseRepository[TradingSession]):
    model = TradingSession

    @retry_on_transient_db_error()
    async def list_running(self) -> list[TradingSession]:
        stmt = select(TradingSession).where(TradingSession.status == TradingSessionStatus.RUNNING)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class ExecutionLogRepository(BaseRepository[ExecutionLog]):
    model = ExecutionLog

    @retry_on_transient_db_error()
    async def list_for_session(
        self, trading_session_id: uuid.UUID, limit: int = 500
    ) -> list[ExecutionLog]:
        stmt = (
            select(ExecutionLog)
            .where(ExecutionLog.trading_session_id == trading_session_id)
            .order_by(ExecutionLog.created_at.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
