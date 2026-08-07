"""FastAPI dependency injection: DB sessions, current-user resolution, RBAC
permission checks. Kept thin per ARCHITECTURE.md §4 — the actual
authorization logic (role/permission bundles) lives in `domain/user.py` and
services, this module only wires it into route handlers.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWTError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.encryption import EnvelopeEncryptor, build_master_key_registry
from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.security import TokenType, decode_token
from app.db.models.user import User
from app.db.session import get_session_factory
from app.repositories.user_repository import UserRepository
from app.services.email_sender import ConsoleEmailSender, EmailSender

_bearer_scheme = HTTPBearer(auto_error=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        yield session


def get_settings_dep() -> Settings:
    return get_settings()


def get_email_sender() -> EmailSender:
    return ConsoleEmailSender()


def get_encryptor(settings: Annotated[Settings, Depends(get_settings_dep)]) -> EnvelopeEncryptor:
    return EnvelopeEncryptor(build_master_key_registry(settings))


def get_client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


async def get_current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> User:
    if credentials is None:
        raise AuthenticationError("Missing bearer token.")
    try:
        claims = decode_token(settings=settings, token=credentials.credentials)
    except PyJWTError as exc:
        raise AuthenticationError("Invalid or expired access token.") from exc

    if claims.get("type") != TokenType.ACCESS.value:
        raise AuthenticationError("Provided token is not an access token.")

    user_repo = UserRepository(db)
    try:
        user_id = uuid.UUID(claims["sub"])
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("Invalid access token subject.") from exc
    user = await user_repo.get_by_id(user_id)
    if user is None:
        raise AuthenticationError("User not found.")
    if user.status in ("suspended", "deactivated"):
        raise AuthenticationError("This account is not active.")

    request.state.user_permissions = set(claims.get("permissions", []))
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_permission(permission: str) -> Any:
    """Returns a FastAPI `Depends(...)` — typed `Any` because `Depends`'
    own return type is deliberately untyped (it can decorate any callable),
    which is what lets this be used both as a route dependency and inside a
    router's `dependencies=[...]` list.
    """

    async def _dependency(
        request: Request, user: Annotated[User, Depends(get_current_user)]
    ) -> User:
        granted: set[str] = getattr(request.state, "user_permissions", set())
        if permission not in granted:
            raise AuthorizationError(f"Missing required permission: {permission}")
        return user

    return Depends(_dependency)
