"""Encrypted exchange-credential vault (envelope encryption).

Design (DATABASE.md §3 `exchange_credentials`, SECURITY.md §2):
- A fresh, random Fernet **data key** is generated per credential record.
- The API key/secret are encrypted with that data key.
- The data key itself is encrypted ("wrapped") with a **master key** held only
  in the application's environment/secrets manager (`CREDENTIAL_VAULT_MASTER_KEY`),
  never in the database.
- The database therefore only ever stores ciphertext (encrypted secret,
  encrypted secret, wrapped data key) — a database leak alone does not expose
  plaintext credentials.

Nothing in this module logs plaintext. Callers must use `mask_secret` (see
app/core/security.py) for anything shown in logs/UI/API responses.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.security import (
    decrypt_with_key,
    encrypt_with_key,
    generate_data_key,
    new_encryption_key_id,
    normalize_master_key,
    unwrap_data_key,
    wrap_data_key,
)


@dataclass(frozen=True)
class EncryptedCredentials:
    encrypted_api_key: str
    encrypted_api_secret: str
    wrapped_data_key: str
    encryption_key_id: str


@dataclass(frozen=True)
class DecryptedCredentials:
    api_key: str
    api_secret: str


class CredentialVault:
    def __init__(self, master_key_raw: str):
        self._master_key = normalize_master_key(master_key_raw)

    def encrypt_credentials(self, api_key: str, api_secret: str) -> EncryptedCredentials:
        if not api_key or not api_secret:
            raise ValueError("api_key and api_secret must be non-empty")
        data_key = generate_data_key()
        return EncryptedCredentials(
            encrypted_api_key=encrypt_with_key(data_key, api_key),
            encrypted_api_secret=encrypt_with_key(data_key, api_secret),
            wrapped_data_key=wrap_data_key(self._master_key, data_key),
            encryption_key_id=new_encryption_key_id(),
        )

    def decrypt_credentials(self, encrypted: EncryptedCredentials) -> DecryptedCredentials:
        data_key = unwrap_data_key(self._master_key, encrypted.wrapped_data_key)
        return DecryptedCredentials(
            api_key=decrypt_with_key(data_key, encrypted.encrypted_api_key),
            api_secret=decrypt_with_key(data_key, encrypted.encrypted_api_secret),
        )

    def rotate_master_key(
        self, encrypted: EncryptedCredentials, new_master_key_raw: str
    ) -> EncryptedCredentials:
        """Re-wrap the data key under a new master key without touching the
        underlying ciphertext of the credentials themselves."""
        data_key = unwrap_data_key(self._master_key, encrypted.wrapped_data_key)
        new_master_key = normalize_master_key(new_master_key_raw)
        return EncryptedCredentials(
            encrypted_api_key=encrypted.encrypted_api_key,
            encrypted_api_secret=encrypted.encrypted_api_secret,
            wrapped_data_key=wrap_data_key(new_master_key, data_key),
            encryption_key_id=new_encryption_key_id(),
        )
