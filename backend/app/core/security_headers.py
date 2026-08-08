"""Security response headers (task spec §"SECURITY HEADERS").

Applied to every response. `Strict-Transport-Security` is only sent outside
`development`/`test` — sending HSTS over a plain-HTTP local dev server would
make browsers refuse to fall back to HTTP on a bad TLS setup, which is
exactly backwards for local development.
"""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import Settings


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, settings: Settings) -> None:
        super().__init__(app)
        self._settings = settings

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # This is a JSON API, not a page renderer — a strict default-src
        # 'none' is safe and never blocks legitimate API responses.
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        if self._settings.environment not in ("development", "test"):
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return response
