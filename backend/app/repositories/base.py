"""Generic async CRUD repository.

Hides SQLAlchemy from callers (CLAUDE.md §4 — `repositories/` is the only
layer that imports the ORM). Concrete repositories subclass this and set
`model`; add bespoke query methods (e.g. `get_by_email`) alongside.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any, Generic, TypeVar

from sqlalchemy import delete as sa_delete
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.base import Base
from app.db.session import retry_on_transient_db_error

ModelType = TypeVar("ModelType", bound=Base)


class BaseRepository(Generic[ModelType]):
    model: type[ModelType]

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @retry_on_transient_db_error()
    async def get(self, id_: uuid.UUID) -> ModelType | None:
        return await self.session.get(self.model, id_)

    @retry_on_transient_db_error()
    async def get_or_404(self, id_: uuid.UUID) -> ModelType:
        obj = await self.get(id_)
        if obj is None:
            raise LookupError(f"{self.model.__name__} with id={id_} not found")
        return obj

    @retry_on_transient_db_error()
    async def list(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        order_by: Any | None = None,
        **filters: Any,
    ) -> Sequence[ModelType]:
        stmt = select(self.model)
        for field, value in filters.items():
            stmt = stmt.where(getattr(self.model, field) == value)
        stmt = stmt.order_by(order_by if order_by is not None else self.model.id)
        stmt = stmt.limit(limit).offset(offset)
        result = await self.session.execute(stmt)
        return result.scalars().all()

    @retry_on_transient_db_error()
    async def count(self, **filters: Any) -> int:
        stmt = select(func.count()).select_from(self.model)
        for field, value in filters.items():
            stmt = stmt.where(getattr(self.model, field) == value)
        result = await self.session.execute(stmt)
        return int(result.scalar_one())

    async def create(self, **fields: Any) -> ModelType:
        obj = self.model(**fields)
        self.session.add(obj)
        await self.session.flush()
        return obj

    async def update(self, obj: ModelType, **fields: Any) -> ModelType:
        for field, value in fields.items():
            setattr(obj, field, value)
        await self.session.flush()
        return obj

    async def delete(self, obj: ModelType) -> None:
        await self.session.delete(obj)
        await self.session.flush()

    @retry_on_transient_db_error()
    async def delete_by_id(self, id_: uuid.UUID) -> bool:
        stmt = sa_delete(self.model).where(self.model.id == id_)
        result = await self.session.execute(stmt)
        return result.rowcount > 0
