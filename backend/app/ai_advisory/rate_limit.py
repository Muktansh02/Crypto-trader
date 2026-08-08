"""Local (platform-side) rate limiting.

Task requirement "RATE LIMITING": per-minute limits, per-hour limits, retry
limits, concurrency limits. Provider-side limits (HTTP 429) are handled
separately as `ProviderRateLimitedError` (`errors.py`) — this module is
about *this platform* refusing to place a call before it ever reaches the
provider, which is both a cost control and a defensive measure against a
runaway trigger loop.

Sliding-window counters with an injectable clock, so tests don't need
`time.sleep`.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from typing import Self

from app.ai_advisory.errors import RateLimitExceededError


class SlidingWindowRateLimiter:
    """Refuses a call once more than `max_calls` occurred in the trailing
    `window_seconds`."""

    def __init__(
        self, *, max_calls: int, window_seconds: float, clock: Callable[[], float] | None = None
    ) -> None:
        self._max_calls = max_calls
        self._window_seconds = window_seconds
        self._clock = clock or time.monotonic
        self._calls: deque[float] = deque()

    def _evict_expired(self) -> None:
        cutoff = self._clock() - self._window_seconds
        while self._calls and self._calls[0] < cutoff:
            self._calls.popleft()

    def check(self) -> None:
        """Raises `RateLimitExceededError` without recording a call."""
        self._evict_expired()
        if len(self._calls) >= self._max_calls:
            raise RateLimitExceededError(
                f"rate limit exceeded: {len(self._calls)}/{self._max_calls} calls "
                f"in the trailing {self._window_seconds}s"
            )

    def record(self) -> None:
        self._calls.append(self._clock())

    def check_and_record(self) -> None:
        self.check()
        self.record()


class ConcurrencyLimiter:
    """Bounded in-flight request counter (task requirement "Concurrency
    limits"). Use as a context manager: `with limiter:` / `async with limiter:`."""

    def __init__(self, *, max_concurrent: int) -> None:
        self._max_concurrent = max_concurrent
        self._in_flight = 0

    @property
    def in_flight(self) -> int:
        return self._in_flight

    def acquire(self) -> None:
        if self._in_flight >= self._max_concurrent:
            raise RateLimitExceededError(
                f"concurrency limit exceeded: {self._in_flight}/{self._max_concurrent} in flight"
            )
        self._in_flight += 1

    def release(self) -> None:
        self._in_flight = max(0, self._in_flight - 1)

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.release()


class RateLimiterGroup:
    """Bundles the per-minute + per-hour limiters the config declares."""

    def __init__(
        self,
        *,
        max_per_minute: int,
        max_per_hour: int,
        max_concurrent: int,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.per_minute = SlidingWindowRateLimiter(
            max_calls=max_per_minute, window_seconds=60.0, clock=clock
        )
        self.per_hour = SlidingWindowRateLimiter(
            max_calls=max_per_hour, window_seconds=3600.0, clock=clock
        )
        self.concurrency = ConcurrencyLimiter(max_concurrent=max_concurrent)

    def check(self) -> None:
        self.per_minute.check()
        self.per_hour.check()

    def record_call(self) -> None:
        self.per_minute.record()
        self.per_hour.record()
