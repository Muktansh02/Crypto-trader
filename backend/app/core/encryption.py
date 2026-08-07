"""Envelope encryption for the Secure API Credential Vault.

Design (SECURITY.md §2, DATABASE.md `exchange_credentials`, DECISIONS.md
ADR-011):

- A master key (KEK — key-encryption-key) is loaded from the environment
  (`VAULT_MASTER_KEY`, base64-encoded 32 bytes), identified by
  `VAULT_MASTER_KEY_VERSION`. In production this env var is populated by the
  secrets manager, never committed. Multiple versions can be registered so a
  master-key rotation only needs to re-wrap data keys, not re-encrypt every
  secret.
- For every encrypted field, a fresh random 256-bit data key (DEK) is
  generated, used once with AES-256-GCM to encrypt the plaintext, and is
  itself encrypted ("wrapped") with the current KEK before storage.
- The stored blob is a compact, versioned, base64-encoded token so it can be
  stored in a single `text` column and is self-describing for decryption and
  future key rotation.
- Plaintext is never logged; encryption/decryption failures raise
  `VaultDecryptionError` without leaking key material or plaintext.
"""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings

_ENVELOPE_FORMAT_VERSION = 1
_DEV_FALLBACK_MASTER_KEY = base64.b64encode(b"dev-only-insecure-32-byte-key!!!").decode()


class VaultConfigurationError(RuntimeError):
    """Raised when the vault master key is missing/invalid for the environment."""


class VaultDecryptionError(RuntimeError):
    """Raised when a ciphertext blob cannot be decrypted (tampering, wrong key, corruption)."""


@dataclass(frozen=True, slots=True)
class MasterKeyRegistry:
    """Resolves a master key by version, supporting rotation without a full re-encrypt."""

    keys_by_version: dict[str, bytes]
    current_version: str

    def current_key(self) -> tuple[str, bytes]:
        return self.current_version, self.keys_by_version[self.current_version]

    def key_for_version(self, version: str) -> bytes:
        try:
            return self.keys_by_version[version]
        except KeyError as exc:
            raise VaultDecryptionError(f"Unknown master key version: {version}") from exc


def _decode_key(raw: str) -> bytes:
    try:
        key = base64.b64decode(raw, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise VaultConfigurationError("VAULT_MASTER_KEY is not valid base64") from exc
    if len(key) != 32:
        raise VaultConfigurationError("VAULT_MASTER_KEY must decode to exactly 32 bytes")
    return key


def build_master_key_registry(settings: Settings) -> MasterKeyRegistry:
    """Build the key registry from configuration.

    Supports an optional `VAULT_MASTER_KEY_EXTRA` env var (JSON map of
    version -> base64 key) so previously-current keys stay available for
    decrypting not-yet-rotated records after a rotation.
    """
    raw_primary = settings.VAULT_MASTER_KEY
    version = settings.VAULT_MASTER_KEY_VERSION or "v1"

    if not raw_primary:
        if settings.ENVIRONMENT in ("development", "test"):
            raw_primary = _DEV_FALLBACK_MASTER_KEY
        else:
            raise VaultConfigurationError("VAULT_MASTER_KEY must be set outside development/test")

    keys: dict[str, bytes] = {version: _decode_key(raw_primary)}

    extra_raw = os.environ.get("VAULT_MASTER_KEY_EXTRA")
    if extra_raw:
        extra_map = json.loads(extra_raw)
        for extra_version, extra_key_b64 in extra_map.items():
            keys[extra_version] = _decode_key(extra_key_b64)

    return MasterKeyRegistry(keys_by_version=keys, current_version=version)


class EnvelopeEncryptor:
    """Encrypts/decrypts individual secret fields using per-record data keys."""

    def __init__(self, registry: MasterKeyRegistry) -> None:
        self._registry = registry

    def encrypt(self, plaintext: str) -> str:
        dek = AESGCM.generate_key(256)
        data_aesgcm = AESGCM(dek)
        data_nonce = os.urandom(12)
        ciphertext = data_aesgcm.encrypt(data_nonce, plaintext.encode("utf-8"), None)

        key_version, kek = self._registry.current_key()
        kek_aesgcm = AESGCM(kek)
        kek_nonce = os.urandom(12)
        wrapped_dek = kek_aesgcm.encrypt(kek_nonce, dek, None)

        envelope = {
            "v": _ENVELOPE_FORMAT_VERSION,
            "kv": key_version,
            "kn": base64.b64encode(kek_nonce).decode(),
            "wdek": base64.b64encode(wrapped_dek).decode(),
            "dn": base64.b64encode(data_nonce).decode(),
            "ct": base64.b64encode(ciphertext).decode(),
        }
        return base64.b64encode(json.dumps(envelope, separators=(",", ":")).encode()).decode()

    def decrypt(self, blob: str) -> str:
        try:
            envelope = json.loads(base64.b64decode(blob))
            if envelope.get("v") != _ENVELOPE_FORMAT_VERSION:
                raise VaultDecryptionError("Unsupported envelope version")

            kek = self._registry.key_for_version(envelope["kv"])
            kek_aesgcm = AESGCM(kek)
            dek = kek_aesgcm.decrypt(
                base64.b64decode(envelope["kn"]), base64.b64decode(envelope["wdek"]), None
            )

            data_aesgcm = AESGCM(dek)
            plaintext = data_aesgcm.decrypt(
                base64.b64decode(envelope["dn"]), base64.b64decode(envelope["ct"]), None
            )
            return plaintext.decode("utf-8")
        except VaultDecryptionError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise VaultDecryptionError("Failed to decrypt vault entry") from exc

    def key_version_of(self, blob: str) -> str:
        envelope = json.loads(base64.b64decode(blob))
        return str(envelope["kv"])

    def needs_rewrap(self, blob: str) -> bool:
        """True if the blob was wrapped with a non-current master key version."""
        return self.key_version_of(blob) != self._registry.current_version

    def rewrap(self, blob: str) -> str:
        """Re-wrap under the current master key without exposing the resulting plaintext."""
        return self.encrypt(self.decrypt(blob))
