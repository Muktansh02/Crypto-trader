from __future__ import annotations

import pytest

pytestmark = pytest.mark.asyncio

STRONG_PASSWORD = "SuperSecret!2026Xy"


async def _register(client, email="alice@example.com", password=STRONG_PASSWORD):
    return await client.post("/api/v1/auth/register", json={"email": email, "password": password})


async def _login(client, email="alice@example.com", password=STRONG_PASSWORD, **kwargs):
    return await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password, **kwargs}
    )


async def test_register_creates_pending_user_with_viewer_role(client):
    resp = await _register(client)
    assert resp.status_code == 201
    body = resp.json()
    assert body["user"]["status"] == "pending_verification"
    assert body["user"]["roles"] == ["viewer"]


async def test_register_duplicate_email_returns_conflict(client):
    await _register(client)
    resp = await _register(client)
    assert resp.status_code == 409


async def test_register_weak_password_rejected(client):
    resp = await _register(client, password="weak")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "validation_error"


async def test_login_success_returns_token_pair(client):
    await _register(client)
    resp = await _login(client)
    assert resp.status_code == 200
    body = resp.json()
    assert body["access_token"]
    assert body["refresh_token"]
    assert body["token_type"] == "bearer"


async def test_login_wrong_password_rejected(client):
    await _register(client)
    resp = await _login(client, password="WrongPassword!123")
    assert resp.status_code == 401


async def test_login_unknown_email_rejected(client):
    resp = await _login(client, email="nobody@example.com")
    assert resp.status_code == 401


async def test_account_locks_after_max_failed_attempts(client, test_settings):
    await _register(client)
    for _ in range(test_settings.MAX_FAILED_LOGIN_ATTEMPTS):
        resp = await _login(client, password="WrongPassword!123")
        assert resp.status_code == 401

    # One more attempt, even with the *correct* password, must now be locked.
    resp = await _login(client)
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "account_locked"


async def test_refresh_rotates_token_and_old_token_is_rejected(client):
    await _register(client)
    login_resp = await _login(client)
    old_refresh = login_resp.json()["refresh_token"]

    refresh_resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert refresh_resp.status_code == 200
    new_refresh = refresh_resp.json()["refresh_token"]
    assert new_refresh != old_refresh

    reuse_resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert reuse_resp.status_code == 401


async def test_refresh_reuse_revokes_entire_session_family(client):
    await _register(client)
    login_resp = await _login(client)
    old_refresh = login_resp.json()["refresh_token"]

    refresh_resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    new_refresh = refresh_resp.json()["refresh_token"]

    # Reusing the rotated-away token is treated as compromise: revoke the family.
    await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})

    still_valid = await client.post("/api/v1/auth/refresh", json={"refresh_token": new_refresh})
    assert still_valid.status_code == 401


async def test_logout_revokes_refresh_token(client):
    await _register(client)
    login_resp = await _login(client)
    refresh_token = login_resp.json()["refresh_token"]

    logout_resp = await client.post("/api/v1/auth/logout", json={"refresh_token": refresh_token})
    assert logout_resp.status_code == 204

    refresh_resp = await client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_resp.status_code == 401


async def test_logout_everywhere_revokes_all_sessions(client):
    await _register(client)
    login1 = await _login(client)
    login2 = await _login(client)
    access_token = login1.json()["access_token"]

    resp = await client.post(
        "/api/v1/auth/logout-everywhere", headers={"Authorization": f"Bearer {access_token}"}
    )
    assert resp.status_code == 204

    for refresh_token in (login1.json()["refresh_token"], login2.json()["refresh_token"]):
        refresh_resp = await client.post(
            "/api/v1/auth/refresh", json={"refresh_token": refresh_token}
        )
        assert refresh_resp.status_code == 401


async def test_change_password_requires_correct_current_password(client):
    await _register(client)
    login_resp = await _login(client)
    access_token = login_resp.json()["access_token"]

    resp = await client.post(
        "/api/v1/auth/password/change",
        json={"current_password": "WrongPassword!123", "new_password": "NewStrongPass!456"},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert resp.status_code == 401


async def test_change_password_success_allows_login_with_new_password(client):
    await _register(client)
    login_resp = await _login(client)
    access_token = login_resp.json()["access_token"]

    resp = await client.post(
        "/api/v1/auth/password/change",
        json={"current_password": STRONG_PASSWORD, "new_password": "NewStrongPass!456"},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert resp.status_code == 204

    old_login = await _login(client)
    assert old_login.status_code == 401
    new_login = await _login(client, password="NewStrongPass!456")
    assert new_login.status_code == 200


async def test_password_reset_flow(client, email_sender):
    await _register(client)

    request_resp = await client.post(
        "/api/v1/auth/password/reset-request", json={"email": "alice@example.com"}
    )
    assert request_resp.status_code == 202
    assert email_sender.last_reset_token is not None

    confirm_resp = await client.post(
        "/api/v1/auth/password/reset-confirm",
        json={"token": email_sender.last_reset_token, "new_password": "ResetPassword!789"},
    )
    assert confirm_resp.status_code == 204

    login_resp = await _login(client, password="ResetPassword!789")
    assert login_resp.status_code == 200


async def test_password_reset_request_for_unknown_email_does_not_leak(client):
    resp = await client.post(
        "/api/v1/auth/password/reset-request", json={"email": "nobody@example.com"}
    )
    assert resp.status_code == 202


async def test_email_verification_flow(client, email_sender):
    await _register(client)
    assert email_sender.last_verification_token is not None

    confirm_resp = await client.post(
        "/api/v1/auth/email/verify-confirm", json={"token": email_sender.last_verification_token}
    )
    assert confirm_resp.status_code == 204

    login_resp = await _login(client)
    me_resp = await client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {login_resp.json()['access_token']}"},
    )
    assert me_resp.json()["status"] == "active"
    assert me_resp.json()["email_verified_at"] is not None


async def test_protected_endpoint_rejects_missing_token(client):
    resp = await client.get("/api/v1/users/me")
    assert resp.status_code == 401


async def test_protected_endpoint_rejects_garbage_token(client):
    resp = await client.get(
        "/api/v1/users/me", headers={"Authorization": "Bearer not-a-real-token"}
    )
    assert resp.status_code == 401
