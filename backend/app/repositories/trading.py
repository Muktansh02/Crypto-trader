from __future__ import annotations

import uuid

from sqlalchemy import select

from app.db.models.enums import OrderStatus, PositionStatus
from app.db.models.trading import Order, Position, Trade
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class OrderRepository(BaseRepository[Order]):
    model = Order

    @retry_on_transient_db_error()
    async def get_by_client_order_id(self, client_order_id: str) -> Order | None:
        stmt = select(Order).where(Order.client_order_id == client_order_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    @retry_on_transient_db_error()
    async def list_open_for_account(self, exchange_account_id: uuid.UUID) -> list[Order]:
        open_statuses = (OrderStatus.PENDING, OrderStatus.OPEN, OrderStatus.PARTIALLY_FILLED)
        stmt = select(Order).where(
            Order.exchange_account_id == exchange_account_id, Order.status.in_(open_statuses)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class TradeRepository(BaseRepository[Trade]):
    model = Trade

    @retry_on_transient_db_error()
    async def list_for_order(self, order_id: uuid.UUID) -> list[Trade]:
        stmt = select(Trade).where(Trade.order_id == order_id).order_by(Trade.executed_at)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())


class PositionRepository(BaseRepository[Position]):
    model = Position

    @retry_on_transient_db_error()
    async def get_open_for_market(
        self, exchange_account_id: uuid.UUID, market_id: uuid.UUID
    ) -> Position | None:
        stmt = select(Position).where(
            Position.exchange_account_id == exchange_account_id,
            Position.market_id == market_id,
            Position.status == PositionStatus.OPEN,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
