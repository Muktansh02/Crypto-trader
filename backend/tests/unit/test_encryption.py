from __future__ import annotations

import base64

import pytest

from app.core.encryption import (
    EnvelopeEncryptor,
    MasterKeyRegistry,
    VaultDecryptionError,
    build_master_key_registry,
)
from app.services.vault_service import mask_secret


def _registry(version: str = "v1") -> MasterKeyRegistry:
    key = base64.b64encode(b"a" * 32).decode()
    return MasterKeyRegistry(
        keys_by_version={version: base64.b64decode(key)}, current_version=version
    )


def test_encrypt_decrypt_roundtrip():
    encryptor = EnvelopeEncryptor(_registry())
    plaintext = "super-secret-api-key-value"
    blob = encryptor.encrypt(plaintext)
    assert blob != plaintext
    assert encryptor.decrypt(blob) == plaintext


def test_encrypt_is_nondeterministic():
    encryptor = EnvelopeEncryptor(_registry())
    blob1 = encryptor.encrypt("same-value")
    blob2 = encryptor.encrypt("same-value")
    assert blob1 != blob2  # fresh random DEK + nonce every time
    assert encryptor.decrypt(blob1) == encryptor.decrypt(blob2) == "same-value"


def test_decrypt_rejects_tampered_ciphertext():
    encryptor = EnvelopeEncryptor(_registry())
    blob = encryptor.encrypt("secret")
    tampered = blob[:-4] + ("AAAA" if blob[-4:] != "AAAA" else "BBBB")
    with pytest.raises(VaultDecryptionError):
        encryptor.decrypt(tampered)


def test_decrypt_rejects_garbage_input():
    encryptor = EnvelopeEncryptor(_registry())
    with pytest.raises(VaultDecryptionError):
        encryptor.decrypt("not-a-valid-envelope")


def test_key_rotation_rewrap():
    key_v1 = base64.b64decode(base64.b64encode(b"a" * 32))
    key_v2 = base64.b64decode(base64.b64encode(b"b" * 32))
    registry_v1 = MasterKeyRegistry(keys_by_version={"v1": key_v1}, current_version="v1")
    encryptor_v1 = EnvelopeEncryptor(registry_v1)
    blob = encryptor_v1.encrypt("rotate-me")

    registry_v2 = MasterKeyRegistry(
        keys_by_version={"v1": key_v1, "v2": key_v2}, current_version="v2"
    )
    encryptor_v2 = EnvelopeEncryptor(registry_v2)

    assert encryptor_v2.needs_rewrap(blob) is True
    rewrapped = encryptor_v2.rewrap(blob)
    assert encryptor_v2.needs_rewrap(rewrapped) is False
    assert encryptor_v2.decrypt(rewrapped) == "rotate-me"


def test_decrypt_fails_with_unknown_key_version():
    registry_v1 = MasterKeyRegistry(
        keys_by_version={"v1": base64.b64decode(base64.b64encode(b"a" * 32))}, current_version="v1"
    )
    blob = EnvelopeEncryptor(registry_v1).encrypt("secret")

    registry_v2_only = MasterKeyRegistry(
        keys_by_version={"v2": base64.b64decode(base64.b64encode(b"b" * 32))}, current_version="v2"
    )
    with pytest.raises(VaultDecryptionError):
        EnvelopeEncryptor(registry_v2_only).decrypt(blob)


def test_build_master_key_registry_uses_dev_fallback_in_test_env(test_settings):
    registry = build_master_key_registry(test_settings)
    assert registry.current_version == test_settings.VAULT_MASTER_KEY_VERSION


def test_mask_secret_short_value_fully_masked():
    assert mask_secret("abcd") == "****"


def test_mask_secret_long_value_shows_edges():
    masked = mask_secret("abcdefgh12345678")
    assert masked.startswith("ab")
    assert masked.endswith("5678")
    assert "*" in masked
