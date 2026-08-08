"""Server-side API rate limiting (task spec §"API RATE LIMITING": "Implement
server-side rate limits ... Do not rely only on frontend throttling.").

Per-client (IP) + per-path-prefix sliding-window counters, in-memory and
process-local — consistent with every other piece of in-process state in
this codebase (`app/ai_advisory/rate_limit.py`, `app/risk/pipeline.py`).
A multi-process deployment would need this backed by Redis/shared state;
documented as a known limitation rather than silently assumed away.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import Settings

#: (path prefix, requests-per-minute setting name) — first match wins, most
#: specific prefix first. Falls back to `rate_limit_default_per_minute`.
_PREFIX_LIMIT_ORDER = (
    "/api/v1/auth",
    "/api/v1/risk",
    "/api/v1/ai",
    "/api/v1/demo",
)


class _SlidingWindowCounter:
    __slots__ = ("_calls", "_window_seconds")

    def __init__(self, window_seconds: float = 60.0) -> None:
        self._calls: deque[float] = deque()
        self._window_seconds = window_seconds

    def hit(self, now: float, limit: int) -> bool:
        """Records a call and returns True if it exceeds `limit`."""
        cutoff = now - self._window_seconds
        while self._calls and self._calls[0] < cutoff:
            self._calls.popleft()
        self._calls.append(now)
        return len(self._calls) > limit


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, settings: Settings) -> None:
        super().__init__(app)
        self._settings = settings
        self._counters: dict[tuple[str, str], _SlidingWindowCounter] = defaultdict(
            _SlidingWindowCounter
        )

    def _limit_for(self, path: str) -> tuple[str, int]:
        s = self._settings
        if path.startswith("/api/v1/auth"):
            return "auth", s.rate_limit_auth_per_minute
        if path.startswith("/api/v1/risk"):
            return "admin", s.rate_limit_admin_per_minute
        if path.startswith("/api/v1/ai"):
            return "ai", s.rate_limit_ai_per_minute
        return "default", s.rate_limit_default_per_minute

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if not self._settings.rate_limit_enabled:
            return await call_next(request)

        # Health checks are consulted extremely frequently by orchestrators
        # (readiness/liveness probes) — exempt them, matching the task
        # spec's own health-check cadence expectations.
        if request.url.path.startswith("/api/v1/health"):
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        bucket, limit = self._limit_for(request.url.path)
        key = (client_ip, bucket)
        counter = self._counters[key]
        if counter.hit(time.monotonic(), limit):
            return JSONResponse(
                status_code=429,
                content={"error": {"code": "rate_limited", "message": "too many requests"}},
                headers={"Retry-After": "60"},
            )
        return await call_next(request)
