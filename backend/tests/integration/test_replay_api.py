from __future__ import annotations

import asyncio


def _create_account(client, **overrides) -> dict:
    body = {"name": "Replay Demo", "base_currency": "USDT", "initial_capital": "1000000"}
    body.update(overrides)
    resp = client.post("/api/v1/demo/accounts", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_replay_session_lifecycle(authed_demo_client):
    from tests.integration.conftest import seed_candles

    app = authed_demo_client.app
    start, end = asyncio.run(seed_candles(app, symbol="BTC-USDT", interval="1h", count=10))
    account = _create_account(authed_demo_client)

    resp = authed_demo_client.post(
        "/api/v1/replay/sessions",
        json={
            "demo_account_id": account["id"],
            "symbol": "BTC-USDT",
            "interval": "1h",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "exchange": "mock",
        },
    )
    assert resp.status_code == 201, resp.text
    session = resp.json()
    assert session["status"] == "paused"
    assert session["cursor_index"] == 0

    speed_resp = authed_demo_client.post(
        f"/api/v1/replay/sessions/{session['id']}/speed", json={"speed": "5x"}
    )
    assert speed_resp.json()["speed"] == "5x"

    advance_resp = authed_demo_client.post(
        f"/api/v1/replay/sessions/{session['id']}/advance", json={"bars": 3}
    )
    assert advance_resp.status_code == 200
    result = advance_resp.json()
    assert result["cursor_index"] == 3
    assert result["bars_processed"] == 3
    assert result["status"] == "paused"

    pause_resp = authed_demo_client.post(f"/api/v1/replay/sessions/{session['id']}/pause")
    assert pause_resp.json()["status"] == "paused"

    final = authed_demo_client.post(
        f"/api/v1/replay/sessions/{session['id']}/advance", json={"bars": 100}
    )
    assert final.json()["status"] == "completed"
    assert final.json()["cursor_index"] == 10


def test_replay_session_requires_owned_demo_account(authed_demo_client, demo_client):
    account = _create_account(authed_demo_client)

    demo_client.post(
        "/api/v1/auth/register",
        json={"email": "intruder@example.com", "password": "correct-horse-battery"},
    )
    login = demo_client.post(
        "/api/v1/auth/login",
        json={"email": "intruder@example.com", "password": "correct-horse-battery"},
    )
    demo_client.headers.update({"Authorization": f"Bearer {login.json()['access_token']}"})

    resp = demo_client.post(
        "/api/v1/replay/sessions",
        json={
            "demo_account_id": account["id"],
            "symbol": "BTC-USDT",
            "interval": "1h",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-02T00:00:00Z",
        },
    )
    assert resp.status_code == 404


def test_replay_with_no_candles_completes_immediately(authed_demo_client):
    account = _create_account(authed_demo_client)
    resp = authed_demo_client.post(
        "/api/v1/replay/sessions",
        json={
            "demo_account_id": account["id"],
            "symbol": "BTC-USDT",
            "interval": "1h",
            "start": "2026-01-01T00:00:00Z",
            "end": "2026-01-02T00:00:00Z",
        },
    )
    session_id = resp.json()["id"]
    advance = authed_demo_client.post(f"/api/v1/replay/sessions/{session_id}/advance", json={})
    assert advance.json()["status"] == "completed"
