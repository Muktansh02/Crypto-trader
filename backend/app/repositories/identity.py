from __future__ import annotations

import uuid

from sqlalchemy import delete as sa_delete
from sqlalchemy import select

from app.db.models.identity import DashboardPreference, Role, User, UserRole
from app.db.session import retry_on_transient_db_error
from app.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User

    @retry_on_transient_db_error()
    async def get_by_email(self, email: str) -> User | None:
        stmt = select(User).where(User.email == email.lower())
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()


class RoleRepository(BaseRepository[Role]):
    model = Role

    @retry_on_transient_db_error()
    async def get_by_name(self, name: str) -> Role | None:
        stmt = select(Role).where(Role.name == name)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()


class UserRoleRepository:
    """`user_roles` has a composite (user_id, role_id) PK, not a surrogate
    `id` — it does not use `BaseRepository`'s id-keyed methods."""

    def __init__(self, session) -> None:
        self.session = session

    async def assign(self, user_id: uuid.UUID, role_id: uuid.UUID) -> UserRole:
        obj = UserRole(user_id=user_id, role_id=role_id)
        self.session.add(obj)
        await self.session.flush()
        return obj

    @retry_on_transient_db_error()
    async def list_for_user(self, user_id: uuid.UUID) -> list[UserRole]:
        stmt = select(UserRole).where(UserRole.user_id == user_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def revoke(self, user_id: uuid.UUID, role_id: uuid.UUID) -> bool:
        stmt = sa_delete(UserRole).where(UserRole.user_id == user_id, UserRole.role_id == role_id)
        result = await self.session.execute(stmt)
        return result.rowcount > 0


class DashboardPreferenceRepository(BaseRepository[DashboardPreference]):
    model = DashboardPreference

    @retry_on_transient_db_error()
    async def get_by_user_id(self, user_id: uuid.UUID) -> DashboardPreference | None:
        stmt = select(DashboardPreference).where(DashboardPreference.user_id == user_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
