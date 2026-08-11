"""SQLAlchemy async engine/session setup.

Deliberately no process-wide singleton engine/session-factory here — each
FastAPI app instance owns its own (created in app/main.py's lifespan and
stored on `app.state`), so multiple app instances (as tests construct) never
cross-contaminate. See app/api/deps.py::get_db.
"""

from __future__ import annotations

import asyncio

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class Base(DeclarativeBase):
    pass


class DatabaseUnavailableError(RuntimeError):
    """Raised by `wait_for_db` when the database never became reachable
    within the configured retry budget — task spec "DATABASE CONNECTION":
    retry logic, health checks, graceful failure."""


def make_engine(settings: Settings | None = None) -> AsyncEngine:
    settings = settings or get_settings()
    # sqlite (test/dev only — production uses Postgres) doesn't support
    # pool_size/max_overflow the way asyncpg's pool does, but has a single
    # writer and, by default, fails a lock conflict immediately rather than
    # waiting for it — under several concurrent background loops (Forward
    # Testing's position-monitor/reconciliation/analysis loops, on top of
    # the request-handling connection) this produced real, intermittent
    # `database is locked` errors in testing. `connect_args["timeout"]`
    # makes aiosqlite/sqlite3 retry internally instead of failing
    # immediately — a correctness fix, not a workaround, since two writers
    # being briefly serialized was always the intended behavior, not an
    # error condition. Real backends get pool tunables instead.
    pool_kwargs: dict[str, object] = {"pool_pre_ping": True}
    if settings.database_url.startswith("sqlite"):
        pool_kwargs["connect_args"] = {"timeout": 30}
    else:
        pool_kwargs.update(
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_timeout=settings.db_pool_timeout_seconds,
            pool_recycle=settings.db_pool_recycle_seconds,
        )
    return create_async_engine(settings.database_url, **pool_kwargs)


def make_session_factory(
    engine=None, settings: Settings | None = None
) -> async_sessionmaker[AsyncSession]:
    engine = engine or make_engine(settings)
    return async_sessionmaker(engine, expire_on_commit=False)


async def wait_for_db(
    engine: AsyncEngine,
    *,
    max_retries: int = 5,
    base_delay_seconds: float = 1.0,
) -> None:
    """Block until `SELECT 1` succeeds or the retry budget is exhausted.

    Exponential backoff (base_delay * 2**attempt), called once from
    `main.py`'s lifespan before migrations run. A database that never
    becomes reachable must fail application startup loudly, not let the
    app boot into a state where every request 500s — task spec "STARTUP
    RECOVERY" step 3 ("Connect database") gates every later step.

    Catches `Exception` broadly rather than `sqlalchemy.exc.SQLAlchemyError`
    specifically — found this session (DECISIONS.md ADR-032) that asyncpg
    raises a bare `ConnectionRefusedError`/`OSError` for a low-level TCP
    connection failure (e.g. Postgres not accepting connections yet during
    container startup ordering) *before* SQLAlchemy gets a chance to wrap it
    as `OperationalError`; catching only `SQLAlchemyError` silently skipped
    the entire retry loop on exactly the failure mode this function exists
    to retry through, verified with a live connection-refused reproduction.
    """
    last_error: Exception | None = None
    for attempt in range(max_retries):
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return
        except Exception as exc:  # noqa: BLE001 - retry loop, not a hot path; see docstring
            last_error = exc
            delay = base_delay_seconds * (2**attempt)
            logger.warning(
                "db_connect_retry",
                attempt=attempt + 1,
                max_retries=max_retries,
                delay_seconds=delay,
                error=str(exc),
            )
            if attempt < max_retries - 1:
                await asyncio.sleep(delay)
    raise DatabaseUnavailableError(
        f"database unreachable after {max_retries} attempts"
    ) from last_error
