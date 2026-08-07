"""Authentication API (API_REFERENCE.md §2)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, get_client_ip, get_db, get_email_sender, get_settings_dep
from app.core.config import Settings
from app.core.exceptions import RateLimitedError
from app.core.rate_limit import InMemoryRateLimiter, RateLimiter
from app.db.models.user import User
from app.schemas.auth import (
    ChangePasswordRequest,
    EmailVerificationConfirmSchema,
    LoginRequest,
    LogoutRequest,
    PasswordResetConfirmSchema,
    PasswordResetRequestSchema,
    RefreshRequest,
    RegisterRequest,
    RegisterResponse,
    TokenPairResponse,
    UserSummary,
)
from app.services.auth_service import AuthService
from app.services.email_sender import EmailSender

router = APIRouter(prefix="/auth", tags=["auth"])

# Process-local limiter: sufficient for a single API instance / dev / tests.
# Swap for a Redis-backed limiter (see app.core.rate_limit) behind multiple
# instances by wiring RATE_LIMIT_BACKEND=redis at the app-factory level.
_rate_limiter: RateLimiter = InMemoryRateLimiter()


async def _enforce_rate_limit(request: Request, *, bucket: str, limit: int) -> None:
    ip = get_client_ip(request) or "unknown"
    allowed = await _rate_limiter.check(f"{bucket}:{ip}", limit=limit, window_seconds=60)
    if not allowed:
        raise RateLimitedError("Too many requests. Please try again later.")


def _user_summary(user: User) -> UserSummary:
    return UserSummary(
        id=user.id, email=user.email, status=user.status, roles=[ur.role.name for ur in user.roles]
    )


@router.post("/register", response_model=RegisterResponse, status_code=201)
async def register(
    payload: RegisterRequest,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    email_sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> RegisterResponse:
    await _enforce_rate_limit(
        request, bucket="register", limit=settings.REGISTER_RATE_LIMIT_PER_MINUTE
    )
    service = AuthService(db, settings, email_sender)
    user = await service.register(
        email=payload.email,
        password=payload.password,
        first_name=payload.first_name,
        last_name=payload.last_name,
        timezone=payload.timezone,
        currency_preference=payload.currency_preference,
        ip_address=get_client_ip(request),
    )
    return RegisterResponse(user=_user_summary(user))


@router.post("/login", response_model=TokenPairResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    email_sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> TokenPairResponse:
    await _enforce_rate_limit(request, bucket="login", limit=settings.LOGIN_RATE_LIMIT_PER_MINUTE)
    service = AuthService(db, settings, email_sender)
    _, token_pair = await service.login(
        email=payload.email,
        password=payload.password,
        remember_me=payload.remember_me,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    return TokenPairResponse(
        access_token=token_pair.access_token,
        refresh_token=token_pair.refresh_token,
        expires_in=token_pair.expires_in,
    )


@router.post("/refresh", response_model=TokenPairResponse)
async def refresh(
    payload: RefreshRequest,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    email_sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> TokenPairResponse:
    service = AuthService(db, settings, email_sender)
    token_pair = await service.refresh(
        refresh_token=payload.refresh_token,
        ip_address=get_client_ip(request),
        user_agent=request.headers.get("User-Agent"),
    )
    return TokenPairResponse(
        access_token=token_pair.access_token,
        refresh_token=token_pair.refresh_token,
        expires_in=token_pair.expires_in,
    )


@router.post("/logout", status_code=204)
async def logout(
    payload: LogoutRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    email_sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> None:
    service = AuthService(db, settings, email_sender)
    await service.logout(refresh_token=payload.refresh_token)


@router.post("/logout-everywhere", status_code=204)
async def logout_everywhere(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    email_sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> None:
    service = AuthService(db, settings, email_sender)
    await service.logout_everywhere(user_id=user.id)


@router.post("/password/change", status_code=204)
async def change_password(
    payload: ChangePasswordRequest,
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    email_sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> None:
    service = AuthService(db, settings, email_sender)
    await service.change_password(
        user=user, current_password=payload.current_password, new_password=payload.new_password
    )


@router.post("/password/reset-request", status_code=202)
async def request_password_reset(
    payload: PasswordResetRequestSchema,
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    email_sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> dict[str, str]:
    await _enforce_rate_limit(
        request, bucket="password-reset", limit=settings.PASSWORD_RESET_RATE_LIMIT_PER_MINUTE
    )
    service = AuthService(db, settings, email_sender)
    await service.request_password_reset(email=payload.email)
    # Always the same response, regardless of whether the email exists, to
    # avoid user-enumeration (SECURITY.md §3).
    return {"message": "If an account exists for this email, a reset link has been sent."}


@router.post("/password/reset-confirm", status_code=204)
async def confirm_password_reset(
    payload: PasswordResetConfirmSchema,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    email_sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> None:
    service = AuthService(db, settings, email_sender)
    await service.confirm_password_reset(token=payload.token, new_password=payload.new_password)


@router.post("/email/verify-request", status_code=202)
async def request_email_verification(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    email_sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> dict[str, str]:
    service = AuthService(db, settings, email_sender)
    await service.request_email_verification(user)
    return {"message": "Verification email sent."}


@router.post("/email/verify-confirm", status_code=204)
async def confirm_email_verification(
    payload: EmailVerificationConfirmSchema,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    email_sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> None:
    service = AuthService(db, settings, email_sender)
    await service.confirm_email_verification(payload.token)


@router.get("/sessions")
async def list_sessions(
    user: CurrentUser,
    db: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings_dep)],
    email_sender: Annotated[EmailSender, Depends(get_email_sender)],
) -> list[dict[str, object]]:
    service = AuthService(db, settings, email_sender)
    sessions = await service.get_active_sessions(user_id=user.id)
    return [
        {
            "id": str(s.id),
            "device_info": s.device_info,
            "ip_address": s.ip_address,
            "remember_me": s.remember_me,
            "created_at": s.created_at.isoformat(),
            "expires_at": s.expires_at.isoformat(),
        }
        for s in sessions
    ]
