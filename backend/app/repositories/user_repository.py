"""Persistence for users and their role assignments (Repository Pattern)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.user import Role, RolePermission, User, UserRole

# Eager-load the full RBAC chain (roles -> role -> role_permissions ->
# permission) in one query set: every caller that loads a User needs role
# names for RBAC checks and, for token issuance, the flattened permission
# codes too — loading it lazily inside an async session raises
# MissingGreenlet, so this is not optional.
_ROLE_LOAD_OPTIONS = (
    selectinload(User.roles)
    .selectinload(UserRole.role)
    .selectinload(Role.permissions)
    .selectinload(RolePermission.permission),
)


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, user_id: uuid.UUID, *, include_deleted: bool = False) -> User | None:
        stmt = select(User).where(User.id == user_id).options(*_ROLE_LOAD_OPTIONS)
        if not include_deleted:
            stmt = stmt.where(User.deleted_at.is_(None))
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_email(self, email: str, *, include_deleted: bool = False) -> User | None:
        stmt = select(User).where(User.email == email.lower()).options(*_ROLE_LOAD_OPTIONS)
        if not include_deleted:
            stmt = stmt.where(User.deleted_at.is_(None))
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_users(self, *, limit: int = 50, offset: int = 0) -> list[User]:
        stmt = (
            select(User)
            .where(User.deleted_at.is_(None))
            .options(*_ROLE_LOAD_OPTIONS)
            .order_by(User.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    def add(self, user: User) -> None:
        self._session.add(user)

    async def assign_role(self, user: User, role: Role) -> None:
        # Flush first: with autoflush disabled (see db/session.py), a prior
        # unflushed add() in this same session would otherwise be invisible
        # to the SELECT below, letting two calls in one session insert a
        # duplicate row and violate the (user_id, role_id) primary key.
        await self._session.flush()

        # Query directly rather than touching `user.roles` — for a
        # just-flushed persistent object that collection is unloaded and a
        # lazy-load attempt here would require sync IO, which async
        # SQLAlchemy sessions cannot perform outside an explicit await.
        stmt = select(UserRole).where(UserRole.user_id == user.id, UserRole.role_id == role.id)
        result = await self._session.execute(stmt)
        if result.scalar_one_or_none() is None:
            self._session.add(UserRole(user_id=user.id, role_id=role.id))

    async def remove_role(self, user: User, role_id: uuid.UUID) -> None:
        stmt = select(UserRole).where(UserRole.user_id == user.id, UserRole.role_id == role_id)
        result = await self._session.execute(stmt)
        user_role = result.scalar_one_or_none()
        if user_role is not None:
            await self._session.delete(user_role)

    async def soft_delete(self, user: User) -> None:
        user.deleted_at = datetime.now(UTC)

    async def flush(self) -> None:
        await self._session.flush()


class RoleRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_name(self, name: str) -> Role | None:
        result = await self._session.execute(select(Role).where(Role.name == name))
        return result.scalar_one_or_none()

    async def list_all(self) -> list[Role]:
        result = await self._session.execute(select(Role).order_by(Role.name))
        return list(result.scalars().all())

    def add(self, role: Role) -> None:
        self._session.add(role)
