"""Shared FastAPI dependencies: DB session, current-user auth, settings."""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.security import decode_token
from app.db.models import User

_bearer = HTTPBearer(auto_error=False)


async def get_db(request: Request) -> AsyncGenerator[AsyncSession, None]:
    # Deliberately uses the session factory this app instance created at
    # startup (request.app.state.session_factory), not a module-level
    # singleton — a process-wide singleton would silently keep pointing at
    # the first app/engine ever constructed, which breaks the moment a
    # second FastAPI app is created against different settings (as tests do).
    factory = request.app.state.session_factory
    async with factory() as session:
        yield session


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    settings: Settings = Depends(get_settings),
    db: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="not authenticated")
    try:
        payload = decode_token(settings, credentials.credentials)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or expired token"
        ) from exc
    if payload.get("type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="not an access token")

    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid token subject"
        ) from exc

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="user not found")
    return user


async def require_authenticated_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    settings: Settings = Depends(get_settings),
) -> str:
    """Signature/expiry-only auth check — no database lookup.

    Task spec "EMERGENCY STOP": "must remain available even when ... market
    data fails, analytics fails. The control path must be as independent as
    reasonably possible." The kill switch and emergency stop are in-memory,
    single-process state (`app/risk/pipeline.py`) with no DB dependency at
    all; gating them behind `get_current_user` (which requires a DB round
    trip to look up the user row) would make the safety control *less*
    available exactly when the database is the thing failing. This
    dependency still requires a validly-signed, unexpired access token — an
    unauthenticated caller still cannot trip the switch — but never touches
    the database, so it stays reachable during a DB outage. Returns the
    token subject (user id string) for logging/audit purposes only.
    """
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="not authenticated")
    try:
        payload = decode_token(settings, credentials.credentials)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid or expired token"
        ) from exc
    if payload.get("type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="not an access token")
    subject = payload.get("sub")
    if not subject:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid token subject"
        )
    return str(subject)
