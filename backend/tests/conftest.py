"""Test configuration.

Integration tests run against a real ephemeral PostgreSQL database
(`crypto_trader_test`) per TESTING.md §2 — SQLite is deliberately not used
for integration tests since this schema relies on Postgres-only features
(JSONB, partial unique indexes) that SQLite only approximates.

Environment variables are set *before* importing anything under `app.*` so
`get_settings()` (an `lru_cache`d singleton) picks up test values on its
first call.
"""

from __future__ import annotations

import base64
import os

os.environ["ENVIRONMENT"] = "test"
os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/crypto_trader_test"
)
os.environ.setdefault("JWT_SECRET_KEY", "test-only-jwt-secret-not-for-production-0123456789")
os.environ.setdefault(
    "VAULT_MASTER_KEY", base64.b64encode(b"test-only-32-byte-vault-key!!!!!").decode()
)
os.environ.setdefault("MAX_FAILED_LOGIN_ATTEMPTS", "3")
os.environ.setdefault("ACCOUNT_LOCKOUT_MINUTES", "15")
# High enough that the shared, process-global rate limiter (app/api/v1/auth.py)
# never interferes with unrelated tests in the same run; rate-limiting logic
# itself is covered directly by tests/unit/test_rate_limit.py.
os.environ.setdefault("LOGIN_RATE_LIMIT_PER_MINUTE", "10000")
os.environ.setdefault("REGISTER_RATE_LIMIT_PER_MINUTE", "10000")
os.environ.setdefault("PASSWORD_RESET_RATE_LIMIT_PER_MINUTE", "10000")

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.deps import get_db, get_email_sender
from app.core.config import get_settings
from app.db import models  # noqa: F401 — registers all tables on Base.metadata
from app.db.base import Base
from app.db.seed import seed_roles_and_permissions
from app.main import app

settings = get_settings()

engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
TestSessionLocal = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)

_PRESERVE_TABLES = {"roles", "permissions", "role_permissions"}


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _setup_database():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with TestSessionLocal() as session:
        await seed_roles_and_permissions(session)
    yield
    await engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def _clean_tables():
    yield
    async with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            if table.name not in _PRESERVE_TABLES:
                await conn.execute(table.delete())


@pytest_asyncio.fixture
async def db_session():
    async with TestSessionLocal() as session:
        yield session


class CapturingEmailSender:
    """Test double that records the last dispatched token instead of sending email."""

    def __init__(self) -> None:
        self.last_verification_token: str | None = None
        self.last_reset_token: str | None = None

    async def send_verification_email(self, *, to_email: str, token: str) -> None:
        self.last_verification_token = token

    async def send_password_reset_email(self, *, to_email: str, token: str) -> None:
        self.last_reset_token = token


@pytest.fixture
def email_sender():
    return CapturingEmailSender()


@pytest_asyncio.fixture
async def client(db_session, email_sender):
    async def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_email_sender] = lambda: email_sender
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.fixture
def test_settings():
    return settings
