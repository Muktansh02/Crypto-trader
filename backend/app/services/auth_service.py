"""Authentication use-case orchestration: register, login, refresh, logout,
password reset, email verification, brute-force protection.

This is the only place password/token business rules live (ARCHITECTURE.md
§4 — authorization/business logic lives in `services/`, not route handlers).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import (
    AccountLockedError,
    AuthenticationError,
    ConflictError,
    NotFoundError,
    ValidationAppError,
)
from app.core.logging import get_logger
from app.core.password_policy import validate_password
from app.core.security import (
    TokenType,
    create_access_token,
    create_signed_token,
    decode_token,
    generate_opaque_secret,
    hash_password,
    hash_token,
    verify_password,
)
from app.db.models.token import EmailVerificationToken, PasswordResetToken, RefreshToken
from app.db.models.user import User
from app.domain.user import RoleName, UserStatus
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.user_repository import RoleRepository, UserRepository
from app.repositories.verification_repository import (
    EmailVerificationRepository,
    PasswordResetRepository,
)
from app.services.audit_service import AuditService
from app.services.email_sender import EmailSender
from app.services.settings_service import SettingsService

logger = get_logger(__name__)

_EMAIL_VERIFICATION_TTL = timedelta(hours=24)
_PASSWORD_RESET_TTL = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int


class AuthService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        email_sender: EmailSender,
    ) -> None:
        self._session = session
        self._settings = settings
        self._email_sender = email_sender
        self._users = UserRepository(session)
        self._roles = RoleRepository(session)
        self._refresh_tokens = RefreshTokenRepository(session)
        self._email_tokens = EmailVerificationRepository(session)
        self._reset_tokens = PasswordResetRepository(session)
        self._audit = AuditService(session)
        self._settings_service = SettingsService(session)

    async def register(
        self,
        *,
        email: str,
        password: str,
        first_name: str | None,
        last_name: str | None,
        timezone: str,
        currency_preference: str,
        ip_address: str | None = None,
    ) -> User:
        normalized_email = email.lower()

        existing = await self._users.get_by_email(normalized_email, include_deleted=True)
        if existing is not None:
            # Do not leak whether the account exists via error message content.
            raise ConflictError("Unable to register with the provided details.")

        policy_result = validate_password(password, self._settings, email=normalized_email)
        if not policy_result.is_valid:
            raise ValidationAppError(
                "Password does not meet policy requirements.",
                details={"errors": policy_result.errors},
            )

        user = User(
            email=normalized_email,
            password_hash=hash_password(password),
            first_name=first_name,
            last_name=last_name,
            timezone=timezone,
            currency_preference=currency_preference,
            status=UserStatus.PENDING_VERIFICATION.value,
        )
        self._users.add(user)
        await self._users.flush()

        viewer_role = await self._roles.get_by_name(RoleName.VIEWER.value)
        if viewer_role is None:
            raise RuntimeError(
                "RBAC seed data missing: 'viewer' role not found. Run app.db.seed at startup."
            )
        await self._users.assign_role(user, viewer_role)

        await self._settings_service.get_or_create(user.id)

        self._audit.record(
            actor_user_id=user.id,
            action="user.registered",
            target_type="user",
            target_id=str(user.id),
            ip_address=ip_address,
        )

        await self._issue_email_verification(user)
        await self._session.commit()
        refreshed = await self._users.get_by_id(user.id)
        assert refreshed is not None  # just committed
        logger.info("user_registered", user_id=str(user.id))
        return refreshed

    async def _issue_email_verification(self, user: User) -> None:
        await self._email_tokens.invalidate_all_for_user(user.id)
        token, jti, expires_at = create_signed_token(
            settings=self._settings,
            user_id=user.id,
            token_type=TokenType.EMAIL_VERIFICATION,
            expires_delta=_EMAIL_VERIFICATION_TTL,
        )
        self._email_tokens.add(
            EmailVerificationToken(
                user_id=user.id, token_hash=hash_token(token), expires_at=expires_at
            )
        )
        await self._email_sender.send_verification_email(to_email=user.email, token=token)

    async def request_email_verification(self, user: User) -> None:
        await self._issue_email_verification(user)
        await self._session.commit()

    async def confirm_email_verification(self, token: str) -> None:
        record = await self._email_tokens.get_valid_by_hash(hash_token(token))
        if record is None:
            raise ValidationAppError("Invalid or expired verification token.")
        user = await self._users.get_by_id(record.user_id)
        if user is None:
            raise NotFoundError("User not found.")
        record.used_at = datetime.now(UTC)
        user.email_verified_at = datetime.now(UTC)
        if user.status == UserStatus.PENDING_VERIFICATION.value:
            user.status = UserStatus.ACTIVE.value
        self._audit.record(
            actor_user_id=user.id,
            action="user.email_verified",
            target_type="user",
            target_id=str(user.id),
        )
        await self._session.commit()

    async def login(
        self,
        *,
        email: str,
        password: str,
        remember_me: bool,
        ip_address: str | None,
        user_agent: str | None,
    ) -> tuple[User, TokenPair]:
        user = await self._users.get_by_email(email.lower())
        if user is None:
            # Constant-shape failure to avoid user-enumeration timing/response differences.
            verify_password(password, "$argon2id$v=19$m=65536,t=3,p=4$" + "a" * 22 + "$" + "a" * 43)
            raise AuthenticationError("Invalid email or password.")

        if user.locked_until is not None and user.locked_until > datetime.now(UTC):
            raise AccountLockedError(
                "Account is temporarily locked due to repeated failed login attempts."
            )

        if user.status in (UserStatus.SUSPENDED.value, UserStatus.DEACTIVATED.value):
            raise AuthenticationError("This account is not active.")

        if user.password_hash is None or not verify_password(password, user.password_hash):
            await self._register_failed_login(user)
            await self._session.commit()
            raise AuthenticationError("Invalid email or password.")

        user.failed_login_attempts = 0
        user.locked_until = None
        user.last_login_at = datetime.now(UTC)

        token_pair = await self._issue_token_pair(
            user, remember_me=remember_me, ip_address=ip_address, user_agent=user_agent
        )
        self._audit.record(
            actor_user_id=user.id,
            action="user.login",
            target_type="user",
            target_id=str(user.id),
            ip_address=ip_address,
        )
        await self._session.commit()
        refreshed = await self._users.get_by_id(user.id)
        assert refreshed is not None  # just committed
        logger.info("user_login", user_id=str(user.id))
        return refreshed, token_pair

    async def _register_failed_login(self, user: User) -> None:
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= self._settings.MAX_FAILED_LOGIN_ATTEMPTS:
            user.locked_until = datetime.now(UTC) + timedelta(
                minutes=self._settings.ACCOUNT_LOCKOUT_MINUTES
            )
            self._audit.record(
                actor_user_id=user.id,
                action="user.account_locked",
                target_type="user",
                target_id=str(user.id),
            )
        logger.warning(
            "login_failed", user_id=str(user.id), failed_attempts=user.failed_login_attempts
        )

    async def _issue_token_pair(
        self,
        user: User,
        *,
        remember_me: bool,
        ip_address: str | None,
        user_agent: str | None,
        family_id: uuid.UUID | None = None,
    ) -> TokenPair:
        roles = [ur.role.name for ur in user.roles]
        permissions = sorted({p.permission.code for ur in user.roles for p in ur.role.permissions})

        access_token, _ = create_access_token(
            settings=self._settings, user_id=user.id, roles=roles, permissions=permissions
        )

        days = (
            self._settings.REFRESH_TOKEN_REMEMBER_ME_EXPIRE_DAYS
            if remember_me
            else self._settings.REFRESH_TOKEN_EXPIRE_DAYS
        )
        refresh_token = generate_opaque_secret()
        expires_at = datetime.now(UTC) + timedelta(days=days)

        self._refresh_tokens.add(
            RefreshToken(
                user_id=user.id,
                token_hash=hash_token(refresh_token),
                family_id=family_id or uuid.uuid4(),
                device_info=user_agent,
                ip_address=ip_address,
                user_agent=user_agent,
                remember_me=remember_me,
                expires_at=expires_at,
            )
        )

        return TokenPair(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=self._settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        )

    async def refresh(
        self, *, refresh_token: str, ip_address: str | None, user_agent: str | None
    ) -> TokenPair:
        token_hash = hash_token(refresh_token)
        record = await self._refresh_tokens.get_by_token_hash(token_hash)
        if record is None:
            raise AuthenticationError("Invalid refresh token.")

        if record.revoked_at is not None:
            # Reuse of an already-rotated/revoked token: treat as a compromised
            # session and revoke the entire family (SECURITY.md §3).
            await self._refresh_tokens.revoke_family(record.family_id)
            await self._session.commit()
            logger.warning("refresh_token_reuse_detected", user_id=str(record.user_id))
            raise AuthenticationError("Refresh token has been revoked.")

        if not record.is_active:
            raise AuthenticationError("Refresh token has expired.")

        user = await self._users.get_by_id(record.user_id)
        if user is None or user.status in (
            UserStatus.SUSPENDED.value,
            UserStatus.DEACTIVATED.value,
        ):
            raise AuthenticationError("Account is not active.")

        await self._refresh_tokens.revoke(record)
        new_pair = await self._issue_token_pair(
            user,
            remember_me=record.remember_me,
            ip_address=ip_address,
            user_agent=user_agent,
            family_id=record.family_id,
        )
        await self._session.flush()
        # Link rotation for auditability.
        new_record = await self._refresh_tokens.get_by_token_hash(
            hash_token(new_pair.refresh_token)
        )
        if new_record is not None:
            record.replaced_by_id = new_record.id
        await self._session.commit()
        return new_pair

    async def logout(self, *, refresh_token: str) -> None:
        record = await self._refresh_tokens.get_by_token_hash(hash_token(refresh_token))
        if record is not None and record.revoked_at is None:
            await self._refresh_tokens.revoke(record)
            await self._session.commit()

    async def logout_everywhere(self, *, user_id: uuid.UUID) -> None:
        await self._refresh_tokens.revoke_all_for_user(user_id)
        self._audit.record(
            actor_user_id=user_id,
            action="user.logout_everywhere",
            target_type="user",
            target_id=str(user_id),
        )
        await self._session.commit()

    async def change_password(
        self, *, user: User, current_password: str, new_password: str
    ) -> None:
        if user.password_hash is None or not verify_password(current_password, user.password_hash):
            raise AuthenticationError("Current password is incorrect.")
        policy_result = validate_password(new_password, self._settings, email=user.email)
        if not policy_result.is_valid:
            raise ValidationAppError(
                "Password does not meet policy requirements.",
                details={"errors": policy_result.errors},
            )
        user.password_hash = hash_password(new_password)
        await self._refresh_tokens.revoke_all_for_user(user.id)
        self._audit.record(
            actor_user_id=user.id,
            action="user.password_changed",
            target_type="user",
            target_id=str(user.id),
        )
        await self._session.commit()

    async def request_password_reset(self, *, email: str) -> None:
        user = await self._users.get_by_email(email.lower())
        if user is None:
            # Always return success shape to the caller regardless — handled by the API layer.
            return
        await self._reset_tokens.invalidate_all_for_user(user.id)
        token, _, expires_at = create_signed_token(
            settings=self._settings,
            user_id=user.id,
            token_type=TokenType.PASSWORD_RESET,
            expires_delta=_PASSWORD_RESET_TTL,
        )
        self._reset_tokens.add(
            PasswordResetToken(user_id=user.id, token_hash=hash_token(token), expires_at=expires_at)
        )
        await self._email_sender.send_password_reset_email(to_email=user.email, token=token)
        self._audit.record(
            actor_user_id=user.id,
            action="user.password_reset_requested",
            target_type="user",
            target_id=str(user.id),
        )
        await self._session.commit()

    async def confirm_password_reset(self, *, token: str, new_password: str) -> None:
        record = await self._reset_tokens.get_valid_by_hash(hash_token(token))
        if record is None:
            raise ValidationAppError("Invalid or expired password reset token.")
        user = await self._users.get_by_id(record.user_id)
        if user is None:
            raise NotFoundError("User not found.")

        policy_result = validate_password(new_password, self._settings, email=user.email)
        if not policy_result.is_valid:
            raise ValidationAppError(
                "Password does not meet policy requirements.",
                details={"errors": policy_result.errors},
            )

        record.used_at = datetime.now(UTC)
        user.password_hash = hash_password(new_password)
        user.failed_login_attempts = 0
        user.locked_until = None
        await self._refresh_tokens.revoke_all_for_user(user.id)
        self._audit.record(
            actor_user_id=user.id,
            action="user.password_reset_completed",
            target_type="user",
            target_id=str(user.id),
        )
        await self._session.commit()

    async def get_active_sessions(self, *, user_id: uuid.UUID) -> list[RefreshToken]:
        return await self._refresh_tokens.list_active_for_user(user_id)

    def decode_access_token(self, token: str) -> dict[str, Any]:
        return decode_token(settings=self._settings, token=token)
