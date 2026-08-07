"""Admin foundation: role management, permission management, user
activation/suspension, audit review. No admin dashboard UI is required in
this phase — only the service/API architecture (per task scope).
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, ValidationAppError
from app.db.models.audit import AuditLog
from app.db.models.user import Role, User
from app.domain.user import RoleName, UserStatus
from app.repositories.user_repository import RoleRepository, UserRepository
from app.services.audit_service import AuditService


class AdminService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._users = UserRepository(session)
        self._roles = RoleRepository(session)
        self._audit = AuditService(session)

    async def list_users(self, *, limit: int = 50, offset: int = 0) -> list[User]:
        return await self._users.list_users(limit=limit, offset=offset)

    async def set_user_status(
        self, *, actor_user_id: uuid.UUID, target_user_id: uuid.UUID, status: str
    ) -> User:
        if status not in {s.value for s in UserStatus}:
            raise ValidationAppError(f"Invalid status: {status}")

        user = await self._users.get_by_id(target_user_id)
        if user is None:
            raise NotFoundError("User not found.")

        before_status = user.status
        user.status = status
        self._audit.record(
            actor_user_id=actor_user_id,
            action="admin.user_status_changed",
            target_type="user",
            target_id=str(target_user_id),
            before={"status": before_status},
            after={"status": status},
        )
        await self._session.commit()
        return user

    async def assign_role(
        self, *, actor_user_id: uuid.UUID, target_user_id: uuid.UUID, role_name: str
    ) -> User:
        if role_name not in {r.value for r in RoleName}:
            raise ValidationAppError(f"Invalid role: {role_name}")

        user = await self._users.get_by_id(target_user_id)
        if user is None:
            raise NotFoundError("User not found.")

        role = await self._roles.get_by_name(role_name)
        if role is None:
            raise NotFoundError(f"Role '{role_name}' does not exist. Seed RBAC data first.")

        await self._users.assign_role(user, role)
        self._audit.record(
            actor_user_id=actor_user_id,
            action="admin.role_assigned",
            target_type="user",
            target_id=str(target_user_id),
            after={"role": role_name},
        )
        await self._session.commit()
        refreshed = await self._users.get_by_id(target_user_id)
        assert refreshed is not None  # just committed
        return refreshed

    async def remove_role(
        self, *, actor_user_id: uuid.UUID, target_user_id: uuid.UUID, role_id: uuid.UUID
    ) -> User:
        user = await self._users.get_by_id(target_user_id)
        if user is None:
            raise NotFoundError("User not found.")

        await self._users.remove_role(user, role_id)
        self._audit.record(
            actor_user_id=actor_user_id,
            action="admin.role_removed",
            target_type="user",
            target_id=str(target_user_id),
            after={"role_id": str(role_id)},
        )
        await self._session.commit()
        refreshed = await self._users.get_by_id(target_user_id)
        assert refreshed is not None  # just committed
        return refreshed

    async def list_roles(self) -> list[Role]:
        return await self._roles.list_all()

    async def list_audit_log(self, *, limit: int = 50, offset: int = 0) -> list[AuditLog]:
        return await self._audit.list_recent(limit=limit, offset=offset)
