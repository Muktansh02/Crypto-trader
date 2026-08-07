"""Async engine, session factory, connection pooling, and retry helpers.

Single place that owns the database connection lifecycle — repositories and
services obtain sessions from here, never construct their own engine
(CLAUDE.md §4 layering rules).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    """Lazily create the process-wide async engine with pooling configured
    from settings (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, etc.).
    """
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.database_url,
            echo=settings.db_echo,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_timeout=settings.db_pool_timeout_seconds,
            pool_recycle=settings.db_pool_recycle_seconds,
            pool_pre_ping=True,
        )
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(), expire_on_commit=False, autoflush=False
        )
    return _session_factory


async def dispose_engine() -> None:
    """Close all pooled connections — call on application shutdown and in
    test teardown to avoid leaking connections across the pytest session.
    """
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None


@asynccontextmanager
async def get_session() -> AsyncIterator[AsyncSession]:
    """Yield a session; the caller controls commit — see `transaction()` for
    the auto-commit/rollback unit-of-work variant used by services.
    """
    session_factory = get_session_factory()
    async with session_factory() as session:
        yield session


# Transient errors worth retrying: connection drops, deadlocks, serialization
# failures. Constraint violations (IntegrityError) are NOT retried — retrying
# a duplicate key or a failed CHECK would never succeed and must surface
# immediately to the caller.
_RETRYABLE_EXCEPTIONS = (OperationalError, DBAPIError)


def retry_on_transient_db_error(max_attempts: int = 3):
    """Decorator applying exponential backoff retry to transient DB errors
    only (connection loss, deadlock). Use on repository/service methods that
    perform a single logical DB operation and are safe to retry idempotently.
    """
    return retry(
        reraise=True,
        stop=stop_after_attempt(max_attempts),
        wait=wait_exponential(multiplier=0.2, min=0.2, max=2),
        retry=retry_if_exception_type(_RETRYABLE_EXCEPTIONS),
    )


@asynccontextmanager
async def transaction() -> AsyncIterator[AsyncSession]:
    """Unit-of-work context manager: commits on clean exit, rolls back and
    re-raises on any exception. Nested `async with transaction()` blocks in
    the same task share one session/transaction via SQLAlchemy's session
    scoping — callers should not call `session.commit()` themselves inside it.
    """
    session_factory = get_session_factory()
    async with session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
