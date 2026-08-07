"""Password hashing and JWT issuance/verification.

Password hashing: Argon2id (SECURITY.md §3 — preferred over bcrypt).
JWT: short-lived access tokens (stateless RBAC claims), opaque-signed refresh
tokens tracked server-side in `refresh_tokens` for revocation (logout,
logout-everywhere, rotation-reuse detection). See DECISIONS.md ADR-009/ADR-010.
"""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings

_password_hasher = PasswordHasher()

_DEV_FALLBACK_JWT_SECRET = "dev-only-insecure-jwt-secret-do-not-use-in-production"  # noqa: S105


class TokenType(StrEnum):
    ACCESS = "access"
    REFRESH = "refresh"
    EMAIL_VERIFICATION = "email_verification"
    PASSWORD_RESET = "password_reset"  # noqa: S105 — token-type label, not a secret


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _password_hasher.check_needs_rehash(password_hash)


def _jwt_secret(settings: Settings) -> str:
    if settings.JWT_SECRET_KEY:
        return settings.JWT_SECRET_KEY
    if settings.ENVIRONMENT in ("development", "test"):
        return _DEV_FALLBACK_JWT_SECRET
    raise RuntimeError("JWT_SECRET_KEY must be set outside development/test")


@dataclass(frozen=True, slots=True)
class AccessTokenClaims:
    user_id: uuid.UUID
    roles: list[str]
    permissions: list[str]
    jti: str
    expires_at: datetime


def create_access_token(
    *,
    settings: Settings,
    user_id: uuid.UUID,
    roles: list[str],
    permissions: list[str],
) -> tuple[str, AccessTokenClaims]:
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    jti = secrets.token_urlsafe(16)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": TokenType.ACCESS.value,
        "roles": roles,
        "permissions": permissions,
        "jti": jti,
        "iat": now,
        "exp": expires_at,
    }
    token = jwt.encode(payload, _jwt_secret(settings), algorithm=settings.JWT_ALGORITHM)
    return token, AccessTokenClaims(
        user_id=user_id, roles=roles, permissions=permissions, jti=jti, expires_at=expires_at
    )


def create_signed_token(
    *,
    settings: Settings,
    user_id: uuid.UUID,
    token_type: TokenType,
    expires_delta: timedelta,
    extra_claims: dict[str, Any] | None = None,
) -> tuple[str, str, datetime]:
    """Create a generic signed JWT for refresh/verification/reset flows.

    Returns (token, jti, expires_at). The caller persists a hash of `jti`
    (or of the whole token) server-side so it can be revoked/consumed.
    """
    now = datetime.now(UTC)
    expires_at = now + expires_delta
    jti = secrets.token_urlsafe(24)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "type": token_type.value,
        "jti": jti,
        "iat": now,
        "exp": expires_at,
        **(extra_claims or {}),
    }
    token = jwt.encode(payload, _jwt_secret(settings), algorithm=settings.JWT_ALGORITHM)
    return token, jti, expires_at


def decode_token(*, settings: Settings, token: str) -> dict[str, Any]:
    """Decode and verify a JWT's signature and expiry. Raises jwt.PyJWTError on failure."""
    return jwt.decode(token, _jwt_secret(settings), algorithms=[settings.JWT_ALGORITHM])


def hash_token(token: str) -> str:
    """One-way hash of an opaque/JWT token for safe server-side storage/lookup."""
    import hashlib

    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_opaque_secret(num_bytes: int = 32) -> str:
    return secrets.token_urlsafe(num_bytes)
