"""Security primitives: password hashing, JWT issuance, and generic envelope
encryption helpers used by the credential vault (services/credential_vault.py).

Nothing in this module ever logs a secret value. See SECURITY.md §2/§3.
"""

from __future__ import annotations

import base64
import datetime as dt
import os
import uuid
from dataclasses import dataclass

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings

_password_hasher = PasswordHasher()


# --- Password hashing (Argon2) ---


def hash_password(plain_password: str) -> str:
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except VerifyMismatchError:
        return False


# --- JWT ---


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


def create_access_token(settings: Settings, subject: str, roles: list[str]) -> str:
    now = dt.datetime.now(dt.UTC)
    payload = {
        "sub": subject,
        "roles": roles,
        "type": "access",
        "iat": now,
        "exp": now + dt.timedelta(seconds=settings.jwt_access_token_ttl_seconds),
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def create_refresh_token(settings: Settings, subject: str) -> str:
    now = dt.datetime.now(dt.UTC)
    payload = {
        "sub": subject,
        "type": "refresh",
        "iat": now,
        "exp": now + dt.timedelta(seconds=settings.jwt_refresh_token_ttl_seconds),
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_token(settings: Settings, token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])


# --- Envelope encryption primitives (used by the credential vault) ---


def generate_data_key() -> bytes:
    """Generate a fresh per-record Fernet data key."""
    return Fernet.generate_key()


def encrypt_with_key(key: bytes, plaintext: str) -> str:
    return Fernet(key).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_with_key(key: bytes, ciphertext: str) -> str:
    try:
        return Fernet(key).decrypt(ciphertext.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("failed to decrypt value: invalid key or corrupted ciphertext") from exc


def wrap_data_key(master_key: bytes, data_key: bytes) -> str:
    """Encrypt (wrap) a per-record data key with the master key."""
    return Fernet(master_key).encrypt(data_key).decode("ascii")


def unwrap_data_key(master_key: bytes, wrapped_data_key: str) -> bytes:
    try:
        return Fernet(master_key).decrypt(wrapped_data_key.encode("ascii"))
    except InvalidToken as exc:
        raise ValueError("failed to unwrap data key: invalid master key") from exc


def normalize_master_key(raw: str) -> bytes:
    """Accept the master key from settings/env as a urlsafe-base64 Fernet key."""
    try:
        Fernet(raw.encode("ascii"))
    except (ValueError, TypeError) as exc:
        raise ValueError(
            "CREDENTIAL_VAULT_MASTER_KEY must be a valid Fernet key "
            '(generate one with `python -c "from cryptography.fernet import Fernet; '
            'print(Fernet.generate_key().decode())"`)'
        ) from exc
    return raw.encode("ascii")


def mask_secret(value: str | None, keep: int = 4) -> str:
    """Return a masked representation safe for logs/UI, e.g. 'ab12********'."""
    if not value:
        return ""
    if len(value) <= keep:
        return "*" * len(value)
    return value[:keep] + "*" * max(4, len(value) - keep)


def new_encryption_key_id() -> str:
    return f"key_{base64.urlsafe_b64encode(os.urandom(6)).decode('ascii').rstrip('=')}"
