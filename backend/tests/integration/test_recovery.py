"""Task spec §"Recovery": "If application restarts during demo trading...
Recover: Open orders, Positions, Portfolio, Account state... Do not lose
trade history."

Simulated by tearing down one FastAPI app/TestClient (closing its engine,
discarding all in-memory state) and constructing a brand new one against the
same on-disk SQLite file — nothing here is held in a process-wide singleton
that a real restart wouldn't also drop, so this exercises exactly the code
path a real restart would (app/services/demo_account_service.py loads
ledger/positions/orders fresh from the DB on every call already; there is no
separate in-memory cache to invalidate).
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import get_settings
from tests.integration.conftest import _TestMarketProvider


@pytest.fixture
def restartable_app(monkeypatch, tmp_path):
    db_path = tmp_path / "recovery.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db_path}")
    monkeypatch.setenv("JWT_SECRET_KEY", "stable-secret-across-restarts")
    monkeypatch.setenv("CREDENTIAL_VAULT_MASTER_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr("app.main.CoinDCXProvider", _TestMarketProvider)
    get_settings.cache_clear()

    def _boot():
        get_settings.cache_clear()
        from app.main import create_app

        return create_app()

    yield _boot
    get_settings.cache_clear()


def test_open_orders_positions_and_portfolio_survive_a_restart(restartable_app):
    app1 = restartable_app()
    with TestClient(app1) as client1:
        client1.post(
            "/api/v1/auth/register",
            json={"email": "trader@example.com", "password": "correct-horse-battery"},
        )
        token = client1.post(
            "/api/v1/auth/login",
            json={"email": "trader@example.com", "password": "correct-horse-battery"},
        ).json()["access_token"]
        client1.headers.update({"Authorization": f"Bearer {token}"})

        account = client1.post(
            "/api/v1/demo/accounts",
            json={"name": "Recovery Test", "base_currency": "USDT", "initial_capital": "1000000"},
        ).json()
        account_id = account["id"]

        # A filled order (establishes a position)...
        client1.post(
            f"/api/v1/demo/accounts/{account_id}/orders",
            json={"symbol": "BTC-USDT", "side": "buy", "order_type": "market", "quantity": "0.01"},
        )
        # ...and a resting, never-filled limit order (must remain OPEN, with
        # its cash reservation intact, after "restart").
        open_order = client1.post(
            f"/api/v1/demo/accounts/{account_id}/orders",
            json={
                "symbol": "BTC-USDT",
                "side": "buy",
                "order_type": "limit",
                "quantity": "0.01",
                "price": "1000",
            },
        ).json()["order"]

        portfolio_before = client1.get(f"/api/v1/demo/accounts/{account_id}/portfolio").json()
        positions_before = client1.get(
            f"/api/v1/demo/accounts/{account_id}/positions", params={"open_only": False}
        ).json()["positions"]
        orders_before = client1.get(f"/api/v1/demo/accounts/{account_id}/orders").json()["orders"]
        trades_before = client1.get(f"/api/v1/demo/accounts/{account_id}/trades").json()["trades"]

    # --- simulate a full process restart: new app, new engine, same DB file ---
    app2 = restartable_app()
    with TestClient(app2) as client2:
        login2 = client2.post(
            "/api/v1/auth/login",
            json={"email": "trader@example.com", "password": "correct-horse-battery"},
        )
        client2.headers.update({"Authorization": f"Bearer {login2.json()['access_token']}"})

        portfolio_after = client2.get(f"/api/v1/demo/accounts/{account_id}/portfolio").json()
        positions_after = client2.get(
            f"/api/v1/demo/accounts/{account_id}/positions", params={"open_only": False}
        ).json()["positions"]
        orders_after = client2.get(f"/api/v1/demo/accounts/{account_id}/orders").json()["orders"]
        trades_after = client2.get(f"/api/v1/demo/accounts/{account_id}/trades").json()["trades"]

        # `as_of` is freshly computed on every call by design — compare
        # everything else, which is the actually-recovered accounting state.
        assert {k: v for k, v in portfolio_after.items() if k != "as_of"} == {
            k: v for k, v in portfolio_before.items() if k != "as_of"
        }
        assert positions_after == positions_before
        assert {o["order_id"] for o in orders_after} == {o["order_id"] for o in orders_before}
        assert trades_after == trades_before

        still_open = next(o for o in orders_after if o["order_id"] == open_order["order_id"])
        assert still_open["status"] == "open"

        # the recovered order can still be cancelled normally — proves its
        # reservation state (locked cash) was reconstructed correctly, not
        # just its row.
        cancel = client2.post(
            f"/api/v1/demo/accounts/{account_id}/orders/{open_order['order_id']}/cancel"
        )
        assert cancel.status_code == 200
        portfolio_after_cancel = client2.get(f"/api/v1/demo/accounts/{account_id}/portfolio").json()
        assert Decimal(portfolio_after_cancel["available_balance"]) > Decimal(
            portfolio_after["available_balance"]
        )
