"""Password strength policy enforcement (SECURITY.md §3)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.config import Settings

# Small, well-known weak/breached password fragments. Not exhaustive — a real
# deployment should check against a maintained breach corpus (e.g. HIBP
# k-anonymity API); this is a deliberately small local baseline.
_COMMON_PASSWORDS = frozenset(
    {
        "password",
        "password123",
        "12345678",
        "123456789",
        "qwerty123",
        "letmein123",
        "admin1234",
        "welcome123",
        "iloveyou1",
        "changeme1",
        "trader123",
        "crypto123",
    }
)

_SPECIAL_CHARS_RE = re.compile(r"[!@#$%^&*()_+\-=\[\]{};':\"\\|,.<>\/?~`]")


@dataclass(frozen=True, slots=True)
class PasswordPolicyResult:
    is_valid: bool
    errors: list[str] = field(default_factory=list)


def validate_password(
    password: str, settings: Settings, *, email: str | None = None
) -> PasswordPolicyResult:
    errors: list[str] = []

    if len(password) < settings.PASSWORD_MIN_LENGTH:
        errors.append(f"Password must be at least {settings.PASSWORD_MIN_LENGTH} characters long.")
    if settings.PASSWORD_REQUIRE_UPPER and not any(c.isupper() for c in password):
        errors.append("Password must contain at least one uppercase letter.")
    if settings.PASSWORD_REQUIRE_LOWER and not any(c.islower() for c in password):
        errors.append("Password must contain at least one lowercase letter.")
    if settings.PASSWORD_REQUIRE_DIGIT and not any(c.isdigit() for c in password):
        errors.append("Password must contain at least one digit.")
    if settings.PASSWORD_REQUIRE_SPECIAL and not _SPECIAL_CHARS_RE.search(password):
        errors.append("Password must contain at least one special character.")
    if password.lower() in _COMMON_PASSWORDS:
        errors.append("Password is too common. Choose a stronger password.")
    if email and email.split("@")[0].lower() in password.lower() and len(email.split("@")[0]) >= 4:
        errors.append("Password must not contain your email address.")

    return PasswordPolicyResult(is_valid=not errors, errors=errors)
