from __future__ import annotations

import pytest

from app.core.rate_limit import InMemoryRateLimiter


@pytest.mark.asyncio
async def test_allows_up_to_limit():
    limiter = InMemoryRateLimiter()
    for _ in range(5):
        assert await limiter.check("key", limit=5, window_seconds=60) is True


@pytest.mark.asyncio
async def test_denies_over_limit():
    limiter = InMemoryRateLimiter()
    for _ in range(5):
        await limiter.check("key", limit=5, window_seconds=60)
    assert await limiter.check("key", limit=5, window_seconds=60) is False


@pytest.mark.asyncio
async def test_different_keys_are_independent():
    limiter = InMemoryRateLimiter()
    for _ in range(5):
        await limiter.check("key-a", limit=5, window_seconds=60)
    assert await limiter.check("key-b", limit=5, window_seconds=60) is True
