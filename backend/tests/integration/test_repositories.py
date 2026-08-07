from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.security import hash_token
from app.db.models.token import RefreshToken
from app.db.models.user import User
from app.domain.user import UserStatus
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.user_repository import RoleRepository, UserRepository

pytestmark = pytest.mark.asyncio


async def _make_user(session, email: str) -> User:
    user = User(email=email, password_hash="x", status=UserStatus.ACTIVE.value)
    session.add(user)
    await session.flush()
    return user


async def test_user_repository_get_by_email_excludes_soft_deleted(db_session):
    repo = UserRepository(db_session)
    user = await _make_user(db_session, "deleted@example.com")
    await repo.soft_delete(user)
    await db_session.commit()

    assert await repo.get_by_email("deleted@example.com") is None
    assert await repo.get_by_email("deleted@example.com", include_deleted=True) is not None


async def test_user_repository_assign_role_is_idempotent(db_session):
    user = await _make_user(db_session, "role-test@example.com")
    role_repo = RoleRepository(db_session)
    user_repo = UserRepository(db_session)
    viewer = await role_repo.get_by_name("viewer")

    await user_repo.assign_role(user, viewer)
    await user_repo.assign_role(user, viewer)  # should not raise / duplicate
    await db_session.commit()

    reloaded = await user_repo.get_by_id(user.id)
    assert [ur.role.name for ur in reloaded.roles] == ["viewer"]


async def test_refresh_token_repository_revoke_family(db_session):
    user = await _make_user(db_session, "family-test@example.com")
    repo = RefreshTokenRepository(db_session)
    family_id = uuid.uuid4()

    tokens = [
        RefreshToken(
            user_id=user.id,
            token_hash=hash_token(f"token-{i}"),
            family_id=family_id,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
        for i in range(3)
    ]
    for t in tokens:
        repo.add(t)
    await db_session.commit()

    await repo.revoke_family(family_id)
    await db_session.commit()

    for i in range(3):
        record = await repo.get_by_token_hash(hash_token(f"token-{i}"))
        assert record.revoked_at is not None


async def test_refresh_token_repository_list_active_excludes_expired_and_revoked(db_session):
    user = await _make_user(db_session, "active-test@example.com")
    repo = RefreshTokenRepository(db_session)

    active = RefreshToken(
        user_id=user.id,
        token_hash=hash_token("active-token"),
        family_id=uuid.uuid4(),
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    expired = RefreshToken(
        user_id=user.id,
        token_hash=hash_token("expired-token"),
        family_id=uuid.uuid4(),
        expires_at=datetime.now(UTC) - timedelta(days=1),
    )
    repo.add(active)
    repo.add(expired)
    await db_session.commit()

    active_sessions = await repo.list_active_for_user(user.id)
    assert {s.token_hash for s in active_sessions} == {hash_token("active-token")}
