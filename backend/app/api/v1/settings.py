"""Centralized Settings API."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, get_db
from app.schemas.settings import UserSettingsResponse, UserSettingsUpdateRequest
from app.services.settings_service import SettingsService

router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("/me", response_model=UserSettingsResponse)
async def get_my_settings(
    user: CurrentUser, db: Annotated[AsyncSession, Depends(get_db)]
) -> UserSettingsResponse:
    service = SettingsService(db)
    settings_row = await service.get_or_create(user.id)
    return UserSettingsResponse.model_validate(settings_row)


@router.put("/me", response_model=UserSettingsResponse)
async def update_my_settings(
    payload: UserSettingsUpdateRequest,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserSettingsResponse:
    service = SettingsService(db)
    updated = await service.update(user.id, payload.model_dump())
    return UserSettingsResponse.model_validate(updated)
