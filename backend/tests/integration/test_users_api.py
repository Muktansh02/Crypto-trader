from __future__ import annotations

import pytest

pytestmark = pytest.mark.asyncio

STRONG_PASSWORD = "SuperSecret!2026Xy"


async def _register_and_login(client, email="bob@example.com"):
    await client.post("/api/v1/auth/register", json={"email": email, "password": STRONG_PASSWORD})
    login_resp = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD}
    )
    return login_resp.json()["access_token"]


async def test_get_my_profile(client):
    token = await _register_and_login(client)
    resp = await client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == "bob@example.com"
    assert body["timezone"] == "UTC"
    assert body["theme_preference"] == "system"


async def test_update_my_profile(client):
    token = await _register_and_login(client)
    resp = await client.put(
        "/api/v1/users/me",
        json={"first_name": "Bob", "theme_preference": "dark", "currency_preference": "EUR"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["first_name"] == "Bob"
    assert body["theme_preference"] == "dark"
    assert body["currency_preference"] == "EUR"


async def test_update_profile_rejects_invalid_theme(client):
    token = await _register_and_login(client)
    resp = await client.put(
        "/api/v1/users/me",
        json={"theme_preference": "not-a-theme"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400


async def test_soft_delete_own_account(client):
    token = await _register_and_login(client)
    resp = await client.delete("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 204

    # Deleted users can no longer authenticate (excluded from lookups by default).
    login_resp = await client.post(
        "/api/v1/auth/login", json={"email": "bob@example.com", "password": STRONG_PASSWORD}
    )
    assert login_resp.status_code == 401
