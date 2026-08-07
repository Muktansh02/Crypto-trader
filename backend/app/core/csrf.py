"""Double-submit-cookie CSRF protection.

Not wired into the default bearer-token JSON API: CSRF is only a risk when a
browser automatically attaches credentials (cookies) to cross-site requests.
This platform's `/api/v1/*` endpoints authenticate via an `Authorization:
Bearer <token>` header that browsers never attach automatically, so classic
CSRF does not apply to them (see DECISIONS.md ADR-012).

This module exists so any *future* cookie-based flow (e.g. a browser-only
refresh-token cookie) can opt in without a redesign: issue `generate_csrf_token`
into a readable cookie, require the SPA echo it in `X-CSRF-Token`, and verify
with `verify_csrf_token` before mutating state.
"""

from __future__ import annotations

import hmac
import secrets


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def verify_csrf_token(cookie_value: str | None, header_value: str | None) -> bool:
    if not cookie_value or not header_value:
        return False
    return hmac.compare_digest(cookie_value, header_value)
