from __future__ import annotations

import datetime as dt

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.domain.exchange import ExchangeAccount, ExchangeBalance, ExchangeConnectionStatus


class FakeCoinDCXProvider:
    """Stands in for the real CoinDCXProvider inside AccountSyncService so
    API-level tests never touch the network."""

    name = "coindcx"
    fail_auth = False

    def __init__(self, settings, *, api_key=None, api_secret=None, rate_limiters=None):
        self.api_key = api_key
        self.api_secret = api_secret

    async def get_account_info(self):
        if FakeCoinDCXProvider.fail_auth:
            from app.domain.errors import AuthenticationError

            raise AuthenticationError("bad credentials", exchange="coindcx")
        return ExchangeAccount(
            exchange="coindcx",
            account_id="acct-1",
            email="test@example.test",
            status="active",
            balances=[],
            synced_at=dt.datetime.now(dt.UTC),
        )

    async def get_balances(self):
        return [ExchangeBalance(currency="USDT", available=100, locked=0)]

    async def get_connection_status(self):
        return ExchangeConnectionStatus(exchange="coindcx", authenticated=True)

    async def aclose(self):
        pass


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")
    monkeypatch.setenv("CREDENTIAL_VAULT_MASTER_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()

    monkeypatch.setattr("app.services.account_sync_service.CoinDCXProvider", FakeCoinDCXProvider)
    FakeCoinDCXProvider.fail_auth = False

    from app.main import create_app

    app = create_app()

    # Schema is auto-created on lifespan startup for non-production
    # environments (see app/main.py) — runs on the TestClient's own portal
    # event loop, so no separate manual asyncio.run() schema setup is needed.
    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()


@pytest.fixture
def authed_client(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "trader@example.com", "password": "correct-horse-battery"},
    )
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "trader@example.com", "password": "correct-horse-battery"},
    )
    token = resp.json()["access_token"]
    client.headers.update({"Authorization": f"Bearer {token}"})
    return client


def test_register_and_login(authed_client):
    assert "Authorization" in authed_client.headers


def test_protected_endpoint_requires_auth(client):
    resp = client.get("/api/v1/exchange/status")
    assert resp.status_code == 401


def test_connect_verify_status_disconnect_flow(authed_client):
    resp = authed_client.post(
        "/api/v1/exchange/connect", json={"api_key": "k" * 10, "api_secret": "s" * 10}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["connected"] is True
    assert "k" * 10 not in resp.text  # plaintext secret never echoed back
    assert body["masked_api_key"].startswith("kkkk")

    resp = authed_client.post("/api/v1/exchange/verify")
    assert resp.status_code == 200
    assert resp.json()["verified"] is True

    resp = authed_client.get("/api/v1/exchange/status")
    assert resp.status_code == 200
    assert resp.json()["live_trading_enabled"] is False

    resp = authed_client.get("/api/v1/account/balances")
    assert resp.status_code == 200
    assert resp.json()["balances"][0]["currency"] == "USDT"

    resp = authed_client.delete("/api/v1/exchange/disconnect")
    assert resp.status_code == 200
    assert resp.json()["disconnected"] is True


def test_connect_with_bad_credentials_is_rejected_and_not_stored(authed_client):
    FakeCoinDCXProvider.fail_auth = True
    resp = authed_client.post(
        "/api/v1/exchange/connect", json={"api_key": "bad", "api_secret": "bad"}
    )
    assert resp.status_code == 401

    resp = authed_client.get("/api/v1/exchange/status")
    assert resp.json()["connection"]["authenticated"] is False


def test_no_order_placement_endpoints_exist(client):
    # Precise check: no path segment is "order"/"orders" (order management),
    # and no mutating (POST/PUT/PATCH) method exists anywhere outside
    # auth/exchange-connection endpoints. Deliberately excludes "orderbook",
    # which is public read-only market data, not order management.
    openapi = client.get("/openapi.json").json()
    paths = openapi["paths"]
    mutating_methods = {"post", "put", "patch"}
    allowed_mutating_paths = {
        "/api/v1/auth/register",
        "/api/v1/auth/login",
        "/api/v1/exchange/connect",
        "/api/v1/exchange/verify",
    }
    for path, methods in paths.items():
        segments = {seg.lower() for seg in path.split("/")}
        assert (
            "order" not in segments and "orders" not in segments
        ), f"unexpected order-management endpoint: {path}"
        for method in methods:
            if method.lower() in mutating_methods:
                assert (
                    path in allowed_mutating_paths
                ), f"unexpected mutating endpoint: {method.upper()} {path}"
