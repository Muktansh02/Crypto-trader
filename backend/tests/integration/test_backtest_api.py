from __future__ import annotations

import asyncio


def test_backtest_with_no_data_returns_no_data_status(authed_demo_client):
    resp = authed_demo_client.post(
        "/api/v1/backtests",
        json={
            "symbol": "BTC-USDT",
            "interval": "1h",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-02T00:00:00Z",
            "initial_capital": "100000",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["backtest"]["status"] == "no_data"


def test_backtest_runs_against_seeded_candles(authed_demo_client):
    from tests.integration.conftest import seed_candles

    app = authed_demo_client.app
    start, end = asyncio.run(seed_candles(app, symbol="BTC-USDT", interval="1h", count=48))

    resp = authed_demo_client.post(
        "/api/v1/backtests",
        json={
            "symbol": "BTC-USDT",
            "interval": "1h",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "initial_capital": "100000",
            "exchange": "mock",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    backtest = body["backtest"]
    assert backtest["status"] == "completed"
    assert backtest["dataset_version"] == "candles-v1"
    assert backtest["software_version"]
    assert backtest["execution_model_version"]

    detail = authed_demo_client.get(f"/api/v1/backtests/{backtest['id']}").json()
    assert detail["backtest"]["id"] == backtest["id"]
    assert isinstance(detail["equity_curve"], list)
    assert (
        len(detail["equity_curve"]) == 48
    )  # one point per bar, even with zero trades (no strategy this phase)


def test_backtest_reproducibility_same_data_same_result(authed_demo_client):
    from tests.integration.conftest import seed_candles

    app = authed_demo_client.app
    start, end = asyncio.run(seed_candles(app, symbol="ETH-USDT", interval="1h", count=24))

    def run():
        resp = authed_demo_client.post(
            "/api/v1/backtests",
            json={
                "symbol": "ETH-USDT",
                "interval": "1h",
                "start": start.isoformat(),
                "end": end.isoformat(),
                "initial_capital": "50000",
                "exchange": "mock",
            },
        )
        return resp.json()["backtest"]

    first = run()
    second = run()
    assert first["final_capital"] == second["final_capital"]
    assert first["total_return_pct"] == second["total_return_pct"]


def test_backtest_list_scoped_to_user(authed_demo_client, demo_client):
    authed_demo_client.post(
        "/api/v1/backtests",
        json={
            "symbol": "BTC-USDT",
            "interval": "1h",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-02T00:00:00Z",
            "initial_capital": "100000",
        },
    )
    demo_client.post(
        "/api/v1/auth/register",
        json={"email": "other2@example.com", "password": "correct-horse-battery"},
    )
    login = demo_client.post(
        "/api/v1/auth/login",
        json={"email": "other2@example.com", "password": "correct-horse-battery"},
    )
    demo_client.headers.update({"Authorization": f"Bearer {login.json()['access_token']}"})
    resp = demo_client.get("/api/v1/backtests")
    assert resp.json()["backtests"] == []
