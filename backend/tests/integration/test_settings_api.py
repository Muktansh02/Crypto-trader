from __future__ import annotations

import pytest

pytestmark = pytest.mark.asyncio

STRONG_PASSWORD = "SuperSecret!2026Xy"


async def _register_and_login(client, email="carol@example.com"):
    await client.post("/api/v1/auth/register", json={"email": email, "password": STRONG_PASSWORD})
    login_resp = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD}
    )
    return login_resp.json()["access_token"]


async def test_get_settings_creates_defaults(client):
    token = await _register_and_login(client)
    resp = await client.get("/api/v1/settings/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    body = resp.json()
    for key in (
        "notification_preferences",
        "dashboard_preferences",
        "trading_settings",
        "risk_settings",
        "ai_preferences",
        "forecasting_settings",
    ):
        assert body[key] == {}


async def test_update_settings_partial_update_only_touches_given_fields(client):
    token = await _register_and_login(client)
    headers = {"Authorization": f"Bearer {token}"}

    await client.put(
        "/api/v1/settings/me",
        json={"risk_settings": {"max_position_pct": 5}},
        headers=headers,
    )
    resp = await client.put(
        "/api/v1/settings/me",
        json={"notification_preferences": {"email": True}},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["notification_preferences"] == {"email": True}
    assert body["risk_settings"] == {"max_position_pct": 5}


async def test_settings_require_auth(client):
    resp = await client.get("/api/v1/settings/me")
    assert resp.status_code == 401
