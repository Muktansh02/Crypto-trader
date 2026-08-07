from __future__ import annotations

import pytest

from app.services.admin_service import AdminService

pytestmark = pytest.mark.asyncio

STRONG_PASSWORD = "SuperSecret!2026Xy"


async def _register_and_login(client, email):
    await client.post("/api/v1/auth/register", json={"email": email, "password": STRONG_PASSWORD})
    login_resp = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": STRONG_PASSWORD}
    )
    return login_resp.json()["access_token"]


async def _promote_to_admin(db_session, email: str) -> None:
    """Test-only shortcut: grant the admin role directly via the service layer,
    bypassing the API (which itself requires an existing admin — a deliberate
    bootstrap gap acceptable at this phase, see SECURITY.md/DECISIONS.md)."""
    from app.repositories.user_repository import UserRepository

    user = await UserRepository(db_session).get_by_email(email)
    admin_service = AdminService(db_session)
    await admin_service.assign_role(
        actor_user_id=user.id, target_user_id=user.id, role_name="admin"
    )


async def test_non_admin_cannot_list_users(client):
    token = await _register_and_login(client, "regular@example.com")
    resp = await client.get("/api/v1/admin/users", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403


async def test_admin_can_list_users(client, db_session):
    await _register_and_login(client, "admin1@example.com")
    await _promote_to_admin(db_session, "admin1@example.com")
    # Re-login: the access token's permissions are embedded at issuance time.
    login_resp = await client.post(
        "/api/v1/auth/login", json={"email": "admin1@example.com", "password": STRONG_PASSWORD}
    )
    token = login_resp.json()["access_token"]

    resp = await client.get("/api/v1/admin/users", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert any(u["email"] == "admin1@example.com" for u in resp.json())


async def test_admin_can_suspend_a_user(client, db_session):
    await _register_and_login(client, "admin2@example.com")
    await _promote_to_admin(db_session, "admin2@example.com")
    login_resp = await client.post(
        "/api/v1/auth/login", json={"email": "admin2@example.com", "password": STRONG_PASSWORD}
    )
    admin_token = login_resp.json()["access_token"]

    target_token = await _register_and_login(client, "target@example.com")
    from app.repositories.user_repository import UserRepository

    target_user = await UserRepository(db_session).get_by_email("target@example.com")

    resp = await client.put(
        f"/api/v1/admin/users/{target_user.id}/status",
        json={"status": "suspended"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "suspended"

    # Suspended user's existing access token is rejected on the next request.
    me_resp = await client.get(
        "/api/v1/users/me", headers={"Authorization": f"Bearer {target_token}"}
    )
    assert me_resp.status_code == 401

    login_resp = await client.post(
        "/api/v1/auth/login", json={"email": "target@example.com", "password": STRONG_PASSWORD}
    )
    assert login_resp.status_code == 401


async def test_admin_audit_log_records_actions(client, db_session):
    await _register_and_login(client, "admin3@example.com")
    await _promote_to_admin(db_session, "admin3@example.com")
    login_resp = await client.post(
        "/api/v1/auth/login", json={"email": "admin3@example.com", "password": STRONG_PASSWORD}
    )
    token = login_resp.json()["access_token"]

    resp = await client.get("/api/v1/admin/audit-log", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    actions = {e["action"] for e in resp.json()}
    assert "user.registered" in actions
    assert "admin.role_assigned" in actions
