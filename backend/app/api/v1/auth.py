"""Minimal authentication endpoints.

Scope note (DECISIONS.md ADR-010): this is a deliberately small subset of the
full Phase 1 auth design in API_REFERENCE.md §2 (register + login only, no
refresh-token rotation, MFA, or RBAC roles yet) — just enough to gate the
Phase 4 exchange/market-data endpoints behind a real authenticated user
rather than leaving them open. Extending to the full design is additive.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.config import Settings, get_settings
from app.core.security import (
    TokenPair,
    create_access_token,
    create_refresh_token,
    hash_password,
    verify_password,
)
from app.db.models import User

router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    id: str
    email: str


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, db: AsyncSession = Depends(get_db)) -> UserResponse:
    existing = await db.execute(select(User).where(User.email == body.email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="email already registered")

    user = User(id=uuid.uuid4(), email=body.email, password_hash=hash_password(body.password))
    db.add(user)
    await db.commit()
    return UserResponse(id=str(user.id), email=user.email)


@router.post("/login", response_model=TokenPair)
async def login(
    body: LoginRequest,
    db: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TokenPair:
    result = await db.execute(select(User).where(User.email == body.email))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid credentials")

    access_token = create_access_token(settings, subject=str(user.id), roles=["trader"])
    refresh_token = create_refresh_token(settings, subject=str(user.id))
    return TokenPair(access_token=access_token, refresh_token=refresh_token)
