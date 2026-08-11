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
    connect_args: dict = {}
    if settings.database_url.startswith("sqlite"):
        # sqlite (test/dev only — production uses Postgres) has a single
        # writer and, by default, fails a lock conflict immediately rather
        # than waiting for it — under several concurrent background loops
        # (Forward Testing's position-monitor/reconciliation/analysis
        # loops, on top of the request-handling connection) this produced
        # real, intermittent `database is locked` errors in this session's
        # own test runs. `timeout` (seconds) makes aiosqlite/sqlite3 retry
        # internally instead of failing immediately — a correctness fix,
        # not a workaround, since two writers being briefly serialized was
        # always the intended behavior, not an error condition.
        connect_args["timeout"] = 30
    return create_async_engine(settings.database_url, pool_pre_ping=True, connect_args=connect_args)


def make_session_factory(
    engine=None, settings: Settings | None = None
) -> async_sessionmaker[AsyncSession]:
    engine = engine or make_engine(settings)
    return async_sessionmaker(engine, expire_on_commit=False)
