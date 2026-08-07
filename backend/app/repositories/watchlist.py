from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.watchlist import Favorite, MarketAlert, Watchlist, WatchlistItem
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class WatchlistRepository(BaseRepository[Watchlist]):
    model = Watchlist

    @retry_on_transient_db_error()
    async def list_for_user(self, user_id: uuid.UUID) -> list[Watchlist]:
        stmt = select(Watchlist).where(Watchlist.user_id == user_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class WatchlistItemRepository(BaseRepository[WatchlistItem]):
    model = WatchlistItem

    @retry_on_transient_db_error()
    async def list_for_watchlist(self, watchlist_id: uuid.UUID) -> list[WatchlistItem]:
        stmt = (
            select(WatchlistItem)
            .where(WatchlistItem.watchlist_id == watchlist_id)
            .order_by(WatchlistItem.sort_order)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class FavoriteRepository(BaseRepository[Favorite]):
    model = Favorite

    @retry_on_transient_db_error()
    async def list_for_user(self, user_id: uuid.UUID) -> list[Favorite]:
        stmt = select(Favorite).where(Favorite.user_id == user_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class MarketAlertRepository(BaseRepository[MarketAlert]):
    model = MarketAlert

    @retry_on_transient_db_error()
    async def list_active_for_market(self, market_id: uuid.UUID) -> list[MarketAlert]:
        stmt = select(MarketAlert).where(
            MarketAlert.market_id == market_id, MarketAlert.is_active.is_(True)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
