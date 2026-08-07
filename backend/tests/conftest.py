"""Shared pytest fixtures.

Integration tests run against a real PostgreSQL database (`crypto_trader_test`
by default, override via `TEST_DB_*` env vars) — no SQLite/mocking, because
this schema leans on Postgres-only features (native ENUM, JSONB, ARRAY,
partitioned tables, CHECK constraints) that a lighter substitute can't
faithfully exercise (TESTING.md §2, "Integration Tests").
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

BACKEND_ROOT = Path(__file__).resolve().parent.parent

# Point every setting/env-var read at the dedicated test database *before*
# any `app.*` module is imported, so `get_settings()` never caches the dev
# database's URL for this process.
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_PORT", "5432")
os.environ.setdefault("DB_NAME", os.environ.get("TEST_DB_NAME", "crypto_trader_test"))
os.environ.setdefault("DB_USER", os.environ.get("TEST_DB_USER", "postgres"))
os.environ.setdefault("DB_PASSWORD", os.environ.get("TEST_DB_PASSWORD", "postgres"))
os.environ.setdefault("CREDENTIALS_ENCRYPTION_KEY", "PGKxvGCqI-nulOFvgQpDLtRDBLZ2t5oxRr_zTHPCP4o=")

from app.core.config import get_settings
from app.db.session import dispose_engine, get_engine, get_session_factory

get_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def _apply_migrations() -> None:
    """Reset the test database to a known-empty state, then run every
    Alembic migration against it once for the whole test session — this is
    what "migration tests" in TASKS.md/CLAUDE.md actually verify: the real
    migration chain (not just `Base.metadata.create_all`) produces a schema
    the app can use.
    """
    settings = get_settings()
    sync_url = settings.sync_database_url

    import psycopg2

    admin_conn = psycopg2.connect(
        host=settings.db_host,
        port=settings.db_port,
        dbname=settings.db_name,
        user=settings.db_user,
        password=settings.db_password.get_secret_value(),
    )
    admin_conn.autocommit = True
    with admin_conn.cursor() as cur:
        cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    admin_conn.close()

    env = os.environ.copy()
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"alembic upgrade head failed:\nstdout={result.stdout}\nstderr={result.stderr}"
        )


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _dispose_engine_at_end(_apply_migrations: None) -> AsyncIterator[None]:
    yield
    await dispose_engine()


@pytest_asyncio.fixture
async def db_session(_apply_migrations: None) -> AsyncIterator[AsyncSession]:
    """A session truncated back to empty after every test — simple,
    Postgres-native, and safe across the partitioned `candles` /
    `order_book_snapshots` tables (nested SAVEPOINT rollback interacts badly
    with declarative partitioning across drivers, so this suite trades a
    little speed for that reliability).

    pytest-asyncio gives each test function its own event loop by default,
    but `app.db.session`'s engine/pool is a process-wide singleton created
    lazily on first use — reused across a new loop, asyncpg's connections
    raise "attached to a different loop". Disposing it here forces a fresh
    engine (and pool) to be created inside *this* test's loop every time.
    """
    await dispose_engine()
    session_factory = get_session_factory()
    async with session_factory() as session:
        yield session
        await session.rollback()

    engine = get_engine()
    async with engine.begin() as conn:
        result = await conn.execute(
            text(
                "SELECT tablename FROM pg_tables "
                "WHERE schemaname = 'public' "
                "AND tablename NOT IN ('alembic_version', 'roles') "  # 'roles' is Alembic-seeded reference data
                "AND tablename !~ '_(20[0-9]{2}_[0-9]{2}|default)$'"  # partition children truncate via their parent
            )
        )
        table_names = [row[0] for row in result]
        if table_names:
            quoted = ", ".join(f'"{name}"' for name in table_names)
            await conn.execute(text(f"TRUNCATE TABLE {quoted} RESTART IDENTITY CASCADE"))
