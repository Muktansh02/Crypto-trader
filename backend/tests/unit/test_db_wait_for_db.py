from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.db.base import DatabaseUnavailableError, wait_for_db


async def test_wait_for_db_succeeds_immediately_when_reachable() -> None:
    engine = create_async_engine("sqlite+aiosqlite://")
    try:
        await wait_for_db(engine, max_retries=3, base_delay_seconds=0.01)
    finally:
        await engine.dispose()


async def test_wait_for_db_retries_and_raises_on_bare_os_error() -> None:
    """Regression test (DECISIONS.md ADR-032): asyncpg raises a bare
    ConnectionRefusedError/OSError for a low-level TCP failure, not a
    sqlalchemy.exc.SQLAlchemyError — wait_for_db must still retry through
    it (verified this session against a real refused connection) rather
    than silently skip the retry loop and propagate immediately."""
    engine = create_async_engine("postgresql+asyncpg://baduser:badpass@127.0.0.1:1/does-not-matter")
    try:
        with pytest.raises(DatabaseUnavailableError, match="unreachable after 3 attempts"):
            await wait_for_db(engine, max_retries=3, base_delay_seconds=0.01)
    finally:
        await engine.dispose()
