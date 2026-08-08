"""Shared fixtures for Phase 5 (Demo Trading / Backtesting / Replay)
integration tests — a TestClient wired to `MockExchangeProvider` for BOTH
the public market client (ticker/order-book for demo order simulation) and
the authenticated account-sync path, so these tests never touch the real
network (TESTING.md §4/§5)."""

from __future__ import annotations

import datetime as dt

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.exchanges.mock.provider import MockExchangeProvider


class _TestMarketProvider(MockExchangeProvider):
    """Stands in for `CoinDCXProvider` as the app's public market-data
    client in `app/main.py`'s lifespan — same constructor shape
    (`CoinDCXProvider(settings)`), plus the `aclose()` the lifespan calls on
    shutdown that `MockExchangeProvider` doesn't define itself."""

    def __init__(self, *_args, **_kwargs):
        super().__init__(has_credentials=False)

    async def aclose(self) -> None:
        return None


@pytest.fixture
def demo_client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")
    monkeypatch.setenv("CREDENTIAL_VAULT_MASTER_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()

    monkeypatch.setattr("app.main.CoinDCXProvider", _TestMarketProvider)

    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()


@pytest.fixture
def authed_demo_client(demo_client):
    demo_client.post(
        "/api/v1/auth/register",
        json={"email": "trader@example.com", "password": "correct-horse-battery"},
    )
    resp = demo_client.post(
        "/api/v1/auth/login",
        json={"email": "trader@example.com", "password": "correct-horse-battery"},
    )
    token = resp.json()["access_token"]
    demo_client.headers.update({"Authorization": f"Bearer {token}"})
    return demo_client


@pytest.fixture
def mock_symbol() -> str:
    return "BTC-USDT"


async def seed_candles(app, *, symbol: str, interval: str, count: int, start_price: int = 100):
    """Directly inserts deterministic OHLCV candles into the app's DB so
    backtest/replay tests don't depend on the historical downloader or
    network access. Uses the app's own session factory so it operates on
    the same (test) database the API requests will read from."""
    from decimal import Decimal

    from app.db.models import Candle as CandleRow

    session_factory = app.state.session_factory
    start = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    async with session_factory() as session:
        for i in range(count):
            price = start_price + (i % 7) - 3  # small deterministic oscillation
            session.add(
                CandleRow(
                    time=start + dt.timedelta(hours=i),
                    exchange="mock",
                    symbol=symbol,
                    interval=interval,
                    open=Decimal(price),
                    high=Decimal(price + 3),
                    low=Decimal(price - 3),
                    close=Decimal(price + 1),
                    volume=Decimal(1000),
                )
            )
        await session.commit()
    return start, start + dt.timedelta(hours=count)
