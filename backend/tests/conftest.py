from __future__ import annotations

import datetime as dt

import pytest
from cryptography.fernet import Fernet
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.db.base import Base


@pytest.fixture
def settings() -> Settings:
    return Settings(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        JWT_SECRET_KEY="test-secret-key-not-for-production",
        CREDENTIAL_VAULT_MASTER_KEY=Fernet.generate_key().decode(),
        COINDCX_MAX_RETRIES=1,
    )


@pytest.fixture
async def db_engine():
    # StaticPool: a bare `:memory:` SQLite DB is private to a single DBAPI
    # connection. Without pinning the engine's pool to one connection, each
    # session_factory() checkout can land on a different (empty) in-memory
    # database, silently losing writes made by an earlier session.
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    from app.db import models  # noqa: F401 - register models on Base.metadata

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture
def session_factory(db_engine) -> async_sessionmaker:
    return async_sessionmaker(db_engine, expire_on_commit=False)


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)
