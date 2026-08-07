"""Cryptographic helpers: credential envelope encryption and password hashing.

Per SECURITY.md §2/§3: exchange API credentials are never stored in plaintext,
and passwords are never stored reversibly. Both concerns are centralized here
so no other module needs to touch a crypto primitive directly.
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken
from passlib.context import CryptContext

from app.core.config import get_settings

_pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password with Argon2. Never store the plaintext."""
    return _pwd_context.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    return _pwd_context.verify(plain_password, password_hash)


class CredentialCipher:
    """Envelope-style symmetric encryption for exchange API credentials.

    Wraps ``cryptography.fernet`` (AES-128-CBC + HMAC) keyed by
    ``CREDENTIALS_ENCRYPTION_KEY``. The application database only ever stores
    the ciphertext produced here — see `api_credentials.secret_encrypted`
    in DATABASE.md.
    """

    def __init__(self, key: str | None = None) -> None:
        resolved_key = key or get_settings().credentials_encryption_key.get_secret_value()
        if not resolved_key:
            raise ValueError(
                "CREDENTIALS_ENCRYPTION_KEY is not configured; refusing to handle "
                "exchange credentials without an encryption key."
            )
        self._fernet = Fernet(resolved_key.encode())

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode()).decode()
        except InvalidToken as exc:
            raise ValueError(
                "Credential ciphertext is invalid or was encrypted with a different key."
            ) from exc


def generate_encryption_key() -> str:
    """Generate a new Fernet key for `CREDENTIALS_ENCRYPTION_KEY` (setup/rotation use only)."""
    return Fernet.generate_key().decode()
