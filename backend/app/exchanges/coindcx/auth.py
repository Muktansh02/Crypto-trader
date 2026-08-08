"""CoinDCX authenticated-request signing.

Mechanism (HMAC-SHA256 over the exact signed JSON body, per CoinDCX's
documented auth scheme): the request body must include a millisecond epoch
`timestamp`, is serialized with no extraneous whitespace, and is signed with
the account's API secret. The resulting hex digest is sent as
`X-AUTH-SIGNATURE` alongside the plaintext API key as `X-AUTH-APIKEY`. The
exact same serialized bytes that were signed must be the bytes sent as the
request body — re-serializing after signing (e.g. via a different
json.dumps call) can silently invalidate the signature.

This is the *only* place HMAC signing happens — no endpoint implements its
own signing logic (CLAUDE.md coding standard: no duplicated auth code).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class SignedRequest:
    body_bytes: bytes
    headers: dict[str, str]


def current_timestamp_ms() -> int:
    return int(time.time() * 1000)


def sign_payload(api_key: str, api_secret: str, payload: dict) -> SignedRequest:
    if "timestamp" not in payload:
        raise ValueError("payload must include a 'timestamp' field")
    body_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    signature = hmac.new(api_secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "X-AUTH-APIKEY": api_key,
        "X-AUTH-SIGNATURE": signature,
    }
    return SignedRequest(body_bytes=body_bytes, headers=headers)


def build_authenticated_payload(extra: dict | None = None) -> dict:
    payload = {"timestamp": current_timestamp_ms()}
    if extra:
        payload.update(extra)
    return payload
