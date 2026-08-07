"""Repositories for `candles` and `order_book_snapshots`.

Neither table has a surrogate `id` (see `app.db.models.market_data`
docstring), so these do not subclass `BaseRepository` — they key on the
natural composite primary key instead.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.market_data import Candle, OrderBookSnapshot
from app.db.session import retry_on_transient_db_error


class CandleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert(self, **fields) -> Candle:
        """Insert a candle, or update OHLCV in place if one already exists
        for (market_id, interval, time) — the live feed may resend the
        current, still-forming candle repeatedly."""
        stmt = pg_insert(Candle).values(**fields)
        update_cols = {
            col: stmt.excluded[col]
            for col in ("open", "high", "low", "close", "volume", "quote_volume", "trade_count")
        }
        stmt = stmt.on_conflict_do_update(
            index_elements=["market_id", "interval", "time"], set_=update_cols
        ).returning(Candle)
        result = await self.session.execute(stmt)
        await self.session.flush()
        return result.scalar_one()

    @retry_on_transient_db_error()
    async def list_range(
        self,
        market_id: uuid.UUID,
        interval: str,
        start: datetime,
        end: datetime,
        limit: int = 1000,
    ) -> list[Candle]:
        stmt = (
            select(Candle)
            .where(
                Candle.market_id == market_id,
                Candle.interval == interval,
                Candle.time >= start,
                Candle.time <= end,
            )
            .order_by(Candle.time)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class OrderBookSnapshotRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, **fields) -> OrderBookSnapshot:
        obj = OrderBookSnapshot(**fields)
        self.session.add(obj)
        await self.session.flush()
        return obj

    @retry_on_transient_db_error()
    async def latest(self, market_id: uuid.UUID) -> OrderBookSnapshot | None:
        stmt = (
            select(OrderBookSnapshot)
            .where(OrderBookSnapshot.market_id == market_id)
            .order_by(OrderBookSnapshot.time.desc(), OrderBookSnapshot.sequence.desc())
            .limit(1)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
