from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from app.exchanges.coindcx.auth import build_authenticated_payload, sign_payload


def test_sign_payload_requires_timestamp():
    with pytest.raises(ValueError):
        sign_payload("key", "secret", {"foo": "bar"})


def test_sign_payload_produces_correct_hmac():
    payload = {"timestamp": 1234567890, "market": "BTCINR"}
    signed = sign_payload("my-api-key", "my-secret", payload)

    expected_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    expected_sig = hmac.new(b"my-secret", expected_body, hashlib.sha256).hexdigest()

    assert signed.body_bytes == expected_body
    assert signed.headers["X-AUTH-SIGNATURE"] == expected_sig
    assert signed.headers["X-AUTH-APIKEY"] == "my-api-key"
    assert signed.headers["Content-Type"] == "application/json"


def test_sign_payload_is_deterministic_for_same_input():
    payload = {"timestamp": 1, "a": 1, "b": 2}
    s1 = sign_payload("k", "s", payload)
    s2 = sign_payload("k", "s", payload)
    assert s1.body_bytes == s2.body_bytes
    assert s1.headers["X-AUTH-SIGNATURE"] == s2.headers["X-AUTH-SIGNATURE"]


def test_sign_payload_changes_with_secret():
    payload = {"timestamp": 1}
    s1 = sign_payload("k", "secret-a", payload)
    s2 = sign_payload("k", "secret-b", payload)
    assert s1.headers["X-AUTH-SIGNATURE"] != s2.headers["X-AUTH-SIGNATURE"]


def test_build_authenticated_payload_includes_timestamp_and_extra():
    payload = build_authenticated_payload({"market": "BTCINR"})
    assert "timestamp" in payload
    assert isinstance(payload["timestamp"], int)
    assert payload["market"] == "BTCINR"
