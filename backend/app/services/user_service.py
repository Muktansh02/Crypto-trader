"""User profile management (self-service)."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.db.models.user import User
from app.repositories.user_repository import UserRepository
from app.services.audit_service import AuditService


class UserService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._users = UserRepository(session)
        self._audit = AuditService(session)

    async def get_profile(self, user_id: uuid.UUID) -> User:
        user = await self._users.get_by_id(user_id)
        if user is None:
            raise NotFoundError("User not found.")
        return user

    async def update_profile(self, user_id: uuid.UUID, updates: dict[str, str | None]) -> User:
        user = await self.get_profile(user_id)
        before = {
            "first_name": user.first_name,
            "last_name": user.last_name,
            "timezone": user.timezone,
            "currency_preference": user.currency_preference,
            "theme_preference": user.theme_preference,
        }
        for field_name, value in updates.items():
            if value is not None:
                setattr(user, field_name, value)
        self._audit.record(
            actor_user_id=user_id,
            action="user.profile_updated",
            target_type="user",
            target_id=str(user_id),
            before=before,
            after={k: v for k, v in updates.items() if v is not None},
        )
        await self._session.commit()
        # `updated_at` is server-generated (onupdate=func.now()) so the ORM
        # marks it expired post-flush; refresh() reloads it (and re-applies
        # the selectin strategy already used for `roles`) inside this
        # awaited call, avoiding a lazy-load attempt outside the greenlet.
        await self._session.refresh(user)
        return user

    async def soft_delete(self, user_id: uuid.UUID) -> None:
        user = await self.get_profile(user_id)
        await self._users.soft_delete(user)
        self._audit.record(
            actor_user_id=user_id, action="user.deleted", target_type="user", target_id=str(user_id)
        )
        await self._session.commit()
