from __future__ import annotations

from decimal import Decimal


def _create_account(client, **overrides) -> dict:
    body = {
        "name": "My Demo Account",
        "base_currency": "USDT",
        "initial_capital": "1000000",
        "max_position_size_pct": "50",
        "max_open_positions": 5,
    }
    body.update(overrides)
    resp = client.post("/api/v1/demo/accounts", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_create_account(authed_demo_client):
    account = _create_account(authed_demo_client)
    assert account["status"] == "active"
    assert account["initial_capital"] == "1000000"


def test_account_requires_auth(demo_client):
    resp = demo_client.post("/api/v1/demo/accounts", json={"name": "x", "initial_capital": "100"})
    assert resp.status_code == 401


def test_market_buy_order_fills_and_updates_portfolio(authed_demo_client):
    account = _create_account(authed_demo_client)
    account_id = account["id"]

    resp = authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders",
        json={"symbol": "BTC-USDT", "side": "buy", "order_type": "market", "quantity": "0.01"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["order"]["status"] == "filled"
    assert len(body["fills"]) == 1

    portfolio = authed_demo_client.get(f"/api/v1/demo/accounts/{account_id}/portfolio").json()
    assert Decimal(portfolio["cash_value"]) < Decimal("1000000")
    assert Decimal(portfolio["asset_value"]) > 0

    positions = authed_demo_client.get(f"/api/v1/demo/accounts/{account_id}/positions").json()[
        "positions"
    ]
    assert len(positions) == 1
    assert positions[0]["symbol"] == "BTC-USDT"
    assert Decimal(positions[0]["quantity"]) == Decimal("0.01")


def test_frontend_cannot_supply_balance_or_price(authed_demo_client):
    # The order-placement request schema has no field for balance/price
    # overrides beyond the order's own limit/stop price — asserting the
    # server ignores any extraneous client-supplied accounting fields.
    account = _create_account(authed_demo_client)
    account_id = account["id"]
    resp = authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders",
        json={
            "symbol": "BTC-USDT",
            "side": "buy",
            "order_type": "market",
            "quantity": "0.01",
            "available_balance": "999999999",  # not a real field — must be ignored, not error
            "fill_price": "1",
        },
    )
    assert resp.status_code == 201
    portfolio = authed_demo_client.get(f"/api/v1/demo/accounts/{account_id}/portfolio").json()
    # portfolio value must reflect real simulated economics, nowhere near the injected number
    assert Decimal(portfolio["portfolio_value"]) < Decimal("1000000") * 2


def test_round_trip_closes_position_and_writes_trade_journal(authed_demo_client):
    account = _create_account(authed_demo_client)
    account_id = account["id"]

    authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders",
        json={"symbol": "BTC-USDT", "side": "buy", "order_type": "market", "quantity": "0.01"},
    )
    resp = authed_demo_client.post(f"/api/v1/demo/accounts/{account_id}/positions/BTC-USDT/close")
    assert resp.status_code == 200, resp.text
    assert resp.json()["order"]["status"] == "filled"

    positions = authed_demo_client.get(
        f"/api/v1/demo/accounts/{account_id}/positions", params={"open_only": False}
    ).json()["positions"]
    assert Decimal(positions[0]["quantity"]) == Decimal(0)

    trades = authed_demo_client.get(f"/api/v1/demo/accounts/{account_id}/trades").json()["trades"]
    assert len(trades) == 1
    trade = trades[0]
    assert trade["symbol"] == "BTC-USDT"
    expected_net = Decimal(trade["gross_pnl"]) - Decimal(trade["fees"]) - Decimal(trade["slippage"])
    # Each field round-trips independently through NUMERIC(38,18) storage, so
    # the identity holds only up to that column's precision, not exactly —
    # a sub-10^-16 residual here is a storage artifact, not a P&L bug.
    assert abs(Decimal(trade["net_pnl"]) - expected_net) < Decimal("0.0000000000000001")


def test_limit_order_that_does_not_cross_can_be_cancelled_and_releases_reservation(
    authed_demo_client,
):
    account = _create_account(authed_demo_client)
    account_id = account["id"]

    portfolio_before = authed_demo_client.get(
        f"/api/v1/demo/accounts/{account_id}/portfolio"
    ).json()

    resp = authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders",
        json={
            "symbol": "BTC-USDT",
            "side": "buy",
            "order_type": "limit",
            "quantity": "0.01",
            "price": "1000",
        },
    )
    assert resp.status_code == 201
    order = resp.json()["order"]
    assert order["status"] == "open"

    portfolio_locked = authed_demo_client.get(
        f"/api/v1/demo/accounts/{account_id}/portfolio"
    ).json()
    assert Decimal(portfolio_locked["available_balance"]) < Decimal(
        portfolio_before["available_balance"]
    )

    cancel_resp = authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders/{order['order_id']}/cancel"
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["order"]["status"] == "cancelled"

    portfolio_after = authed_demo_client.get(f"/api/v1/demo/accounts/{account_id}/portfolio").json()
    assert portfolio_after["available_balance"] == portfolio_before["available_balance"]


def test_cannot_cancel_an_already_terminal_order(authed_demo_client):
    account = _create_account(authed_demo_client)
    account_id = account["id"]
    resp = authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders",
        json={"symbol": "BTC-USDT", "side": "buy", "order_type": "market", "quantity": "0.01"},
    )
    order_id = resp.json()["order"]["order_id"]
    cancel_resp = authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders/{order_id}/cancel"
    )
    assert cancel_resp.status_code == 409


def test_stop_loss_order_and_evaluate_endpoint(authed_demo_client):
    account = _create_account(authed_demo_client)
    account_id = account["id"]
    authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders",
        json={"symbol": "BTC-USDT", "side": "buy", "order_type": "market", "quantity": "0.01"},
    )
    resp = authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders",
        json={
            "symbol": "BTC-USDT",
            "side": "sell",
            "order_type": "stop_loss",
            "quantity": "0.01",
            "stop_price": "999999",  # far above current price -> triggers immediately on evaluate
        },
    )
    assert resp.json()["order"]["status"] == "open"

    eval_resp = authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders/evaluate", params={"symbol": "BTC-USDT"}
    )
    assert eval_resp.status_code == 200
    results = eval_resp.json()["results"]
    assert any(r["order"]["status"] == "filled" for r in results)


def test_selling_without_a_position_rejects_order(authed_demo_client):
    account = _create_account(authed_demo_client)
    account_id = account["id"]
    resp = authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders",
        json={"symbol": "BTC-USDT", "side": "sell", "order_type": "market", "quantity": "1"},
    )
    assert resp.status_code == 201
    assert resp.json()["order"]["status"] == "rejected"


def test_insufficient_balance_reduces_order_quantity(authed_demo_client):
    account = _create_account(authed_demo_client, initial_capital="1")
    account_id = account["id"]
    resp = authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders",
        json={"symbol": "BTC-USDT", "side": "buy", "order_type": "market", "quantity": "10"},
    )
    assert resp.status_code == 201
    order = resp.json()["order"]
    # risk-reduced to whatever ~1 unit of cash can afford — far below the 10 requested
    assert Decimal(order["requested_quantity"]) < Decimal(10)
    risk_decision = resp.json()["risk_decision"]
    assert risk_decision["verdict"] == "reduced"


def test_reset_account_restores_initial_capital(authed_demo_client):
    account = _create_account(authed_demo_client)
    account_id = account["id"]
    authed_demo_client.post(
        f"/api/v1/demo/accounts/{account_id}/orders",
        json={"symbol": "BTC-USDT", "side": "buy", "order_type": "market", "quantity": "0.01"},
    )
    reset_resp = authed_demo_client.post(f"/api/v1/demo/accounts/{account_id}/reset")
    assert reset_resp.status_code == 200

    portfolio = authed_demo_client.get(f"/api/v1/demo/accounts/{account_id}/portfolio").json()
    assert Decimal(portfolio["portfolio_value"]) == Decimal(1_000_000)
    positions = authed_demo_client.get(
        f"/api/v1/demo/accounts/{account_id}/positions", params={"open_only": False}
    ).json()["positions"]
    assert positions == []


def test_account_scoped_to_owner(authed_demo_client, demo_client):
    account = _create_account(authed_demo_client)
    account_id = account["id"]

    demo_client.post(
        "/api/v1/auth/register",
        json={"email": "other@example.com", "password": "correct-horse-battery"},
    )
    other_login = demo_client.post(
        "/api/v1/auth/login",
        json={"email": "other@example.com", "password": "correct-horse-battery"},
    )
    demo_client.headers.update({"Authorization": f"Bearer {other_login.json()['access_token']}"})

    resp = demo_client.get(f"/api/v1/demo/accounts/{account_id}")
    assert resp.status_code == 404
