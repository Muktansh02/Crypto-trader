from __future__ import annotations

import uuid
from datetime import timedelta

import jwt
import pytest

from app.core.security import (
    TokenType,
    create_access_token,
    create_signed_token,
    decode_token,
    hash_password,
    hash_token,
    needs_rehash,
    verify_password,
)


def test_hash_password_roundtrip():
    hashed = hash_password("CorrectHorseBattery9!")
    assert hashed != "CorrectHorseBattery9!"
    assert verify_password("CorrectHorseBattery9!", hashed)


def test_verify_password_rejects_wrong_password():
    hashed = hash_password("CorrectHorseBattery9!")
    assert not verify_password("WrongPassword1!", hashed)


def test_verify_password_rejects_malformed_hash():
    assert not verify_password("anything", "not-a-real-hash")


def test_needs_rehash_false_for_fresh_hash():
    hashed = hash_password("CorrectHorseBattery9!")
    assert needs_rehash(hashed) is False


def test_create_access_token_roundtrip(test_settings):
    user_id = uuid.uuid4()
    token, claims = create_access_token(
        settings=test_settings, user_id=user_id, roles=["viewer"], permissions=["users:read_self"]
    )
    decoded = decode_token(settings=test_settings, token=token)
    assert decoded["sub"] == str(user_id)
    assert decoded["type"] == TokenType.ACCESS.value
    assert decoded["roles"] == ["viewer"]
    assert decoded["permissions"] == ["users:read_self"]
    assert claims.user_id == user_id


def test_decode_token_rejects_tampered_signature(test_settings):
    user_id = uuid.uuid4()
    token, _ = create_access_token(
        settings=test_settings, user_id=user_id, roles=[], permissions=[]
    )
    tampered = token[:-2] + ("aa" if token[-2:] != "aa" else "bb")
    with pytest.raises(jwt.PyJWTError):
        decode_token(settings=test_settings, token=tampered)


def test_decode_token_rejects_expired_token(test_settings):
    user_id = uuid.uuid4()
    token, _, _ = create_signed_token(
        settings=test_settings,
        user_id=user_id,
        token_type=TokenType.EMAIL_VERIFICATION,
        expires_delta=timedelta(seconds=-1),
    )
    with pytest.raises(jwt.PyJWTError):
        decode_token(settings=test_settings, token=token)


def test_hash_token_is_deterministic_and_one_way():
    token = "some-opaque-refresh-token"
    h1 = hash_token(token)
    h2 = hash_token(token)
    assert h1 == h2
    assert h1 != token
