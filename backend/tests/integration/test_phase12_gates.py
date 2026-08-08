"""Integration tests for the fail-closed gates added in DECISIONS.md
ADR-032: operational-state and market-data-staleness checks in front of
demo order placement, plus admin-auth enforcement on the Risk Engine's
mutating endpoints and the security/rate-limit middleware."""

from __future__ import annotations

from app.ops.state import OperationalState


def _create_account(client, **overrides) -> dict:
    body = {
        "name": "Gate Test Account",
        "base_currency": "USDT",
        "initial_capital": "1000000",
        "max_position_size_pct": "50",
        "max_open_positions": 5,
    }
    body.update(overrides)
    resp = client.post("/api/v1/demo/accounts", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _place_order(client, account_id: str, *, symbol: str = "BTC-USDT"):
    return client.post(
        f"/api/v1/demo/accounts/{account_id}/orders",
        json={"symbol": symbol, "side": "buy", "order_type": "market", "quantity": "0.01"},
    )


def test_halted_state_blocks_new_orders(authed_demo_client):
    account = _create_account(authed_demo_client)
    app = authed_demo_client.app

    app.state.system_state.set_state(OperationalState.HALTED, reason="test", actor="test-suite")
    resp = _place_order(authed_demo_client, account["id"])
    assert resp.status_code == 503
    assert "halted" in resp.json()["detail"].lower()

    app.state.system_state.set_state(OperationalState.NORMAL, reason="recovered")
    resp = _place_order(authed_demo_client, account["id"])
    assert resp.status_code == 201


def test_maintenance_mode_blocks_new_orders(authed_demo_client):
    account = _create_account(authed_demo_client)
    app = authed_demo_client.app

    app.state.system_state.set_state(OperationalState.MAINTENANCE, reason="ops")
    resp = _place_order(authed_demo_client, account["id"])
    assert resp.status_code == 503

    app.state.system_state.set_state(OperationalState.NORMAL, reason="done")
    resp = _place_order(authed_demo_client, account["id"])
    assert resp.status_code == 201


def test_stale_market_data_blocks_orders_for_that_symbol_only(authed_demo_client):
    account = _create_account(authed_demo_client)
    app = authed_demo_client.app

    tracker = app.state.market_health
    tracker.record_update("coindcx", "BTC-USDT", "ticker")
    # Force staleness without needing to sleep past the real threshold.
    tracker.stale_after_seconds = -1

    resp = _place_order(authed_demo_client, account["id"], symbol="BTC-USDT")
    assert resp.status_code == 503
    assert "stale" in resp.json()["detail"].lower()

    # A symbol market_health has never tracked is UNKNOWN, not STALE — not
    # blocked (see DemoAccountService._raise_if_new_orders_blocked docstring).
    resp = _place_order(authed_demo_client, account["id"], symbol="ETH-USDT")
    assert resp.status_code == 201


def test_recovering_market_data_unblocks_orders(authed_demo_client):
    account = _create_account(authed_demo_client)
    app = authed_demo_client.app

    tracker = app.state.market_health
    tracker.record_update("coindcx", "BTC-USDT", "ticker")
    tracker.stale_after_seconds = -1
    assert _place_order(authed_demo_client, account["id"]).status_code == 503

    tracker.stale_after_seconds = 3600
    tracker.record_update("coindcx", "BTC-USDT", "ticker")
    assert _place_order(authed_demo_client, account["id"]).status_code == 201


def test_readiness_reports_degraded_when_halted(authed_demo_client):
    app = authed_demo_client.app
    app.state.system_state.set_state(OperationalState.HALTED, reason="test")
    resp = authed_demo_client.get("/api/v1/health/ready")
    body = resp.json()
    assert body["ready_for_trading"] is False
    assert body["checks"]["operational_state"] == "HALTED"
    app.state.system_state.set_state(OperationalState.NORMAL, reason="reset")


def test_security_headers_present(demo_client):
    resp = demo_client.get("/api/v1/health")
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert "content-security-policy" in resp.headers


def test_rate_limit_returns_429_after_exceeding_admin_limit(authed_demo_client):
    app = authed_demo_client.app
    app.state.settings.rate_limit_admin_per_minute = 3

    responses = [authed_demo_client.get("/api/v1/risk/config") for _ in range(6)]
    statuses = [r.status_code for r in responses]
    assert 429 in statuses

    # Security headers must survive RateLimitMiddleware short-circuiting a
    # request before it reaches the app — middleware add-order matters here
    # (app/main.py::create_app's comment explains why SecurityHeaders is
    # added last/outermost).
    rate_limited = next(r for r in responses if r.status_code == 429)
    assert rate_limited.headers["x-content-type-options"] == "nosniff"
