"""Centralized settings orchestration (User/Trading/Risk/Notification/
Dashboard/future-AI/future-Forecasting preferences)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.settings import UserSettings
from app.repositories.settings_repository import SettingsRepository


class SettingsService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._repo = SettingsRepository(session)

    async def get_or_create(self, user_id: uuid.UUID) -> UserSettings:
        settings_row = await self._repo.get_for_user(user_id)
        if settings_row is None:
            settings_row = UserSettings(user_id=user_id)
            self._repo.add(settings_row)
            await self._session.flush()
        return settings_row

    async def update(
        self, user_id: uuid.UUID, updates: dict[str, dict[str, Any] | None]
    ) -> UserSettings:
        settings_row = await self.get_or_create(user_id)
        for field_name, value in updates.items():
            if value is not None:
                setattr(settings_row, field_name, value)
        await self._session.commit()
        await self._session.refresh(settings_row)
        return settings_row
