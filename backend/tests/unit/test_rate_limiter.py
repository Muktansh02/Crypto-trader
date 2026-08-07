from __future__ import annotations

import time

import pytest

from app.services.rate_limiter import RateLimiterRegistry, TokenBucketRateLimiter


@pytest.mark.asyncio
async def test_acquire_permits_up_to_burst_immediately():
    limiter = TokenBucketRateLimiter(rate_per_sec=10, burst=3, max_concurrent=10)
    start = time.monotonic()
    for _ in range(3):
        await limiter.acquire()
    elapsed = time.monotonic() - start
    assert elapsed < 0.05
    assert limiter.metrics.requests_permitted == 3
    assert limiter.metrics.requests_throttled == 0


@pytest.mark.asyncio
async def test_acquire_throttles_beyond_burst():
    limiter = TokenBucketRateLimiter(rate_per_sec=20, burst=1, max_concurrent=10)
    await limiter.acquire()  # consumes the only burst token
    start = time.monotonic()
    await limiter.acquire()  # must wait ~1/20s for refill
    elapsed = time.monotonic() - start
    assert elapsed >= 0.03
    assert limiter.metrics.requests_throttled >= 1


@pytest.mark.asyncio
async def test_retry_after_cooldown_blocks_acquisition():
    limiter = TokenBucketRateLimiter(rate_per_sec=100, burst=5, max_concurrent=10)
    limiter.note_retry_after(0.05)
    start = time.monotonic()
    await limiter.acquire()
    elapsed = time.monotonic() - start
    assert elapsed >= 0.04
    assert limiter.metrics.retry_after_events == 1


def test_rejects_non_positive_rate():
    with pytest.raises(ValueError):
        TokenBucketRateLimiter(rate_per_sec=0)


@pytest.mark.asyncio
async def test_registry_reuses_limiter_for_same_key():
    registry = RateLimiterRegistry()
    a = registry.get_or_create("k", rate_per_sec=5)
    b = registry.get_or_create("k", rate_per_sec=5)
    assert a is b
    await a.acquire()
    assert registry.metrics()["k"]["requests_permitted"] == 1
