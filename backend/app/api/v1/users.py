"""User Profile API (API_REFERENCE.md — Users)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, get_db
from app.db.models.user import User
from app.schemas.user import UserProfileResponse, UserProfileUpdateRequest
from app.services.user_service import UserService

router = APIRouter(prefix="/users", tags=["users"])


def _to_response(user: User) -> UserProfileResponse:
    return UserProfileResponse(
        id=user.id,
        email=user.email,
        first_name=user.first_name,
        last_name=user.last_name,
        timezone=user.timezone,
        currency_preference=user.currency_preference,
        theme_preference=user.theme_preference,
        status=user.status,
        roles=[ur.role.name for ur in user.roles],
        mfa_enabled=user.mfa_enabled,
        email_verified_at=user.email_verified_at,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


@router.get("/me", response_model=UserProfileResponse)
async def get_my_profile(user: CurrentUser) -> UserProfileResponse:
    return _to_response(user)


@router.put("/me", response_model=UserProfileResponse)
async def update_my_profile(
    payload: UserProfileUpdateRequest,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserProfileResponse:
    service = UserService(db)
    updated = await service.update_profile(user.id, payload.model_dump())
    return _to_response(updated)


@router.delete("/me", status_code=204)
async def delete_my_account(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    service = UserService(db)
    await service.soft_delete(user.id)
