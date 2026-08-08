from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from app.services.credential_vault import CredentialVault


def test_encrypt_decrypt_roundtrip():
    vault = CredentialVault(Fernet.generate_key().decode())
    encrypted = vault.encrypt_credentials("my-api-key", "my-api-secret")
    decrypted = vault.decrypt_credentials(encrypted)
    assert decrypted.api_key == "my-api-key"
    assert decrypted.api_secret == "my-api-secret"


def test_ciphertext_does_not_contain_plaintext():
    vault = CredentialVault(Fernet.generate_key().decode())
    encrypted = vault.encrypt_credentials("super-secret-key", "super-secret-value")
    assert "super-secret-key" not in encrypted.encrypted_api_key
    assert "super-secret-value" not in encrypted.encrypted_api_secret
    assert "super-secret-key" not in encrypted.wrapped_data_key


def test_wrong_master_key_cannot_decrypt():
    vault_a = CredentialVault(Fernet.generate_key().decode())
    vault_b = CredentialVault(Fernet.generate_key().decode())
    encrypted = vault_a.encrypt_credentials("key", "secret")
    with pytest.raises(ValueError):
        vault_b.decrypt_credentials(encrypted)


def test_rejects_empty_credentials():
    vault = CredentialVault(Fernet.generate_key().decode())
    with pytest.raises(ValueError):
        vault.encrypt_credentials("", "secret")
    with pytest.raises(ValueError):
        vault.encrypt_credentials("key", "")


def test_invalid_master_key_format_rejected():
    with pytest.raises(ValueError):
        CredentialVault("not-a-valid-fernet-key")


def test_rotate_master_key_preserves_credentials():
    old_key = Fernet.generate_key().decode()
    new_key = Fernet.generate_key().decode()
    vault_old = CredentialVault(old_key)
    encrypted = vault_old.encrypt_credentials("key", "secret")

    rotated = vault_old.rotate_master_key(encrypted, new_key)
    vault_new = CredentialVault(new_key)
    decrypted = vault_new.decrypt_credentials(rotated)
    assert decrypted.api_key == "key"
    assert decrypted.api_secret == "secret"

    # old master key can no longer unwrap the rotated data key
    with pytest.raises(ValueError):
        vault_old.decrypt_credentials(rotated)


def test_each_encryption_uses_a_fresh_data_key():
    vault = CredentialVault(Fernet.generate_key().decode())
    e1 = vault.encrypt_credentials("key", "secret")
    e2 = vault.encrypt_credentials("key", "secret")
    assert e1.wrapped_data_key != e2.wrapped_data_key
    assert e1.encrypted_api_key != e2.encrypted_api_key
