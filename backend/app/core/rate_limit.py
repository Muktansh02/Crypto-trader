"""Fixed-window rate limiting, used for brute-force protection on sensitive
endpoints (SECURITY.md §5, ROADMAP.md Phase 1).

Two backends implement the same `RateLimiter` protocol:
- `InMemoryRateLimiter`: process-local, used in dev/tests/single-instance.
- `RedisRateLimiter`: shared across API instances, used in production
  (`RATE_LIMIT_BACKEND=redis`).
"""

from __future__ import annotations

import time
from typing import Protocol, runtime_checkable

from redis.asyncio import Redis


@runtime_checkable
class RateLimiter(Protocol):
    async def check(self, key: str, *, limit: int, window_seconds: int) -> bool:
        """Return True if the call is allowed, False if the limit is exceeded."""
        ...


class InMemoryRateLimiter:
    def __init__(self) -> None:
        self._buckets: dict[str, tuple[int, float]] = {}

    async def check(self, key: str, *, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        count, window_start = self._buckets.get(key, (0, now))
        if now - window_start >= window_seconds:
            count, window_start = 0, now
        count += 1
        self._buckets[key] = (count, window_start)
        return count <= limit


class RedisRateLimiter:
    def __init__(self, redis: Redis[str]) -> None:
        self._redis = redis

    async def check(self, key: str, *, limit: int, window_seconds: int) -> bool:
        redis_key = f"ratelimit:{key}"
        async with self._redis.pipeline(transaction=True) as pipe:
            pipe.incr(redis_key)
            pipe.expire(redis_key, window_seconds, nx=True)
            count, _ = await pipe.execute()
        return int(count) <= limit
