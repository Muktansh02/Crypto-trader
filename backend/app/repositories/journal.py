from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.journal import TradeJournalEntry
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class TradeJournalEntryRepository(BaseRepository[TradeJournalEntry]):
    model = TradeJournalEntry

    @retry_on_transient_db_error()
    async def list_for_user(self, user_id: uuid.UUID, limit: int = 100) -> list[TradeJournalEntry]:
        stmt = (
            select(TradeJournalEntry)
            .where(TradeJournalEntry.user_id == user_id)
            .order_by(TradeJournalEntry.created_at.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
