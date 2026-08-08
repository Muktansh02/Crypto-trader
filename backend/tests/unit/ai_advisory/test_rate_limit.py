from __future__ import annotations

import pytest

from app.ai_advisory.errors import RateLimitExceededError
from app.ai_advisory.rate_limit import (
    ConcurrencyLimiter,
    RateLimiterGroup,
    SlidingWindowRateLimiter,
)


def test_sliding_window_allows_up_to_max_calls() -> None:
    clock = [0.0]
    limiter = SlidingWindowRateLimiter(max_calls=3, window_seconds=60.0, clock=lambda: clock[0])
    for _ in range(3):
        limiter.check_and_record()
    with pytest.raises(RateLimitExceededError):
        limiter.check_and_record()


def test_sliding_window_evicts_old_calls_outside_window() -> None:
    clock = [0.0]
    limiter = SlidingWindowRateLimiter(max_calls=2, window_seconds=60.0, clock=lambda: clock[0])
    limiter.check_and_record()
    limiter.check_and_record()
    with pytest.raises(RateLimitExceededError):
        limiter.check()

    clock[0] = 61.0
    limiter.check()  # should not raise: first two calls have aged out


def test_concurrency_limiter_blocks_beyond_max() -> None:
    limiter = ConcurrencyLimiter(max_concurrent=1)
    limiter.acquire()
    with pytest.raises(RateLimitExceededError):
        limiter.acquire()
    limiter.release()
    limiter.acquire()  # should succeed again after release


def test_concurrency_limiter_as_context_manager() -> None:
    limiter = ConcurrencyLimiter(max_concurrent=1)
    with limiter:
        assert limiter.in_flight == 1
    assert limiter.in_flight == 0


def test_rate_limiter_group_checks_both_minute_and_hour() -> None:
    clock = [0.0]
    group = RateLimiterGroup(
        max_per_minute=100, max_per_hour=1, max_concurrent=5, clock=lambda: clock[0]
    )
    group.check()
    group.record_call()
    with pytest.raises(RateLimitExceededError):
        group.check()
