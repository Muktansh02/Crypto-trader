"""SQLAlchemy async engine/session setup.

Deliberately no process-wide singleton engine/session-factory here — each
FastAPI app instance owns its own (created in app/main.py's lifespan and
stored on `app.state`), so multiple app instances (as tests construct) never
cross-contaminate. See app/api/deps.py::get_db.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import Settings, get_settings


class Base(DeclarativeBase):
    pass


def make_engine(settings: Settings | None = None):
    settings = settings or get_settings()
    return create_async_engine(settings.database_url, pool_pre_ping=True)


def make_session_factory(
    engine=None, settings: Settings | None = None
) -> async_sessionmaker[AsyncSession]:
    engine = engine or make_engine(settings)
    return async_sessionmaker(engine, expire_on_commit=False)
