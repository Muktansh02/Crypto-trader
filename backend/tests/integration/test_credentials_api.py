from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.asyncio

STRONG_PASSWORD = "SuperSecret!2026Xy"


async def _register_and_login(client, email):
    await client.post("/api/v1/auth/register", json={"email": email, "password": STRONG_PASSWORD})
    login_resp = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD}
    )
    return login_resp.json()["access_token"]


async def test_create_credential_never_returns_plaintext(client):
    token = await _register_and_login(client, "dave@example.com")
    resp = await client.post(
        "/api/v1/credentials",
        json={
            "exchange_name": "coindcx",
            "api_key": "my-secret-api-key",
            "api_secret": "my-secret-value",
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert "api_key" not in body
    assert "api_secret" not in body
    assert "my-secret-api-key" not in json.dumps(body)
    assert "my-secret-value" not in json.dumps(body)
    assert body["masked_api_key"] != "my-secret-api-key"


async def test_create_duplicate_active_credential_conflicts(client):
    token = await _register_and_login(client, "erin@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    payload = {"exchange_name": "coindcx", "api_key": "key1", "api_secret": "secret1"}

    first = await client.post("/api/v1/credentials", json=payload, headers=headers)
    assert first.status_code == 201
    second = await client.post("/api/v1/credentials", json=payload, headers=headers)
    assert second.status_code == 409


async def test_rotate_credential_creates_new_version_and_deactivates_old(client):
    token = await _register_and_login(client, "frank@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    create_resp = await client.post(
        "/api/v1/credentials",
        json={"exchange_name": "binance", "api_key": "key1", "api_secret": "secret1"},
        headers=headers,
    )
    credential_id = create_resp.json()["id"]

    rotate_resp = await client.post(
        f"/api/v1/credentials/{credential_id}/rotate",
        json={"api_key": "key2", "api_secret": "secret2"},
        headers=headers,
    )
    assert rotate_resp.status_code == 200
    body = rotate_resp.json()
    assert body["id"] != credential_id
    assert body["version"] == 2
    assert body["status"] == "active"

    listed = await client.get("/api/v1/credentials", headers=headers)
    active_ids = {c["id"] for c in listed.json()}
    assert credential_id not in active_ids
    assert body["id"] in active_ids


async def test_revoke_credential(client):
    token = await _register_and_login(client, "grace@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    create_resp = await client.post(
        "/api/v1/credentials",
        json={"exchange_name": "kraken", "api_key": "key1", "api_secret": "secret1"},
        headers=headers,
    )
    credential_id = create_resp.json()["id"]

    revoke_resp = await client.delete(f"/api/v1/credentials/{credential_id}", headers=headers)
    assert revoke_resp.status_code == 204

    listed = await client.get("/api/v1/credentials", headers=headers)
    assert credential_id not in {c["id"] for c in listed.json()}


async def test_credentials_are_isolated_per_user(client):
    token_a = await _register_and_login(client, "userA@example.com")
    token_b = await _register_and_login(client, "userB@example.com")

    create_resp = await client.post(
        "/api/v1/credentials",
        json={"exchange_name": "okx", "api_key": "key1", "api_secret": "secret1"},
        headers={"Authorization": f"Bearer {token_a}"},
    )
    credential_id = create_resp.json()["id"]

    listed_b = await client.get(
        "/api/v1/credentials", headers={"Authorization": f"Bearer {token_b}"}
    )
    assert listed_b.json() == []

    revoke_by_b = await client.delete(
        f"/api/v1/credentials/{credential_id}", headers={"Authorization": f"Bearer {token_b}"}
    )
    assert revoke_by_b.status_code == 404


async def test_create_credential_rejects_unsupported_exchange(client):
    token = await _register_and_login(client, "henry@example.com")
    resp = await client.post(
        "/api/v1/credentials",
        json={"exchange_name": "not-a-real-exchange", "api_key": "key1", "api_secret": "secret1"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 400
