"""Central rate-limit manager.

A simple async token-bucket per limiter key (e.g. "coindcx:public",
"coindcx:private"), plus a bounded-concurrency gate and `Retry-After` cooldown
handling. All CoinDCX REST calls go through an instance of this before hitting
the network — see app/services/http_client.py.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass


@dataclass
class RateLimiterMetrics:
    requests_permitted: int = 0
    requests_throttled: int = 0
    total_wait_seconds: float = 0.0
    retry_after_events: int = 0

    def as_dict(self) -> dict:
        return {
            "requests_permitted": self.requests_permitted,
            "requests_throttled": self.requests_throttled,
            "total_wait_seconds": round(self.total_wait_seconds, 3),
            "retry_after_events": self.retry_after_events,
        }


class TokenBucketRateLimiter:
    """Async token bucket. `rate_per_sec` tokens refill continuously; `burst`
    caps how many can accumulate. `acquire()` waits (never rejects) until a
    token is available, respecting any active `Retry-After` cooldown."""

    def __init__(self, rate_per_sec: float, burst: int | None = None, max_concurrent: int = 10):
        if rate_per_sec <= 0:
            raise ValueError("rate_per_sec must be positive")
        self._rate = rate_per_sec
        self._capacity = burst or max(1, int(rate_per_sec))
        self._tokens = float(self._capacity)
        self._updated_at = time.monotonic()
        self._lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._cooldown_until: float = 0.0
        self.metrics = RateLimiterMetrics()

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._updated_at
        self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
        self._updated_at = now

    async def acquire(self) -> None:
        waited_total = 0.0
        async with self._semaphore:
            while True:
                async with self._lock:
                    now = time.monotonic()
                    if now < self._cooldown_until:
                        wait_for = self._cooldown_until - now
                    else:
                        self._refill()
                        if self._tokens >= 1:
                            self._tokens -= 1
                            self.metrics.requests_permitted += 1
                            if waited_total > 0:
                                self.metrics.total_wait_seconds += waited_total
                            return
                        wait_for = (1 - self._tokens) / self._rate
                self.metrics.requests_throttled += 1
                waited_total += wait_for
                await asyncio.sleep(wait_for)

    def note_retry_after(self, retry_after_seconds: float) -> None:
        """Exchange responded 429 with a Retry-After — block all further
        acquisitions on this limiter until it elapses."""
        self.metrics.retry_after_events += 1
        self._cooldown_until = max(
            self._cooldown_until, time.monotonic() + max(0.0, retry_after_seconds)
        )


class RateLimiterRegistry:
    """Keyed collection of rate limiters, e.g. one per (exchange, endpoint class)."""

    def __init__(self):
        self._limiters: dict[str, TokenBucketRateLimiter] = {}

    def get_or_create(
        self, key: str, rate_per_sec: float, max_concurrent: int = 10, burst: int | None = None
    ) -> TokenBucketRateLimiter:
        if key not in self._limiters:
            self._limiters[key] = TokenBucketRateLimiter(
                rate_per_sec=rate_per_sec, burst=burst, max_concurrent=max_concurrent
            )
        return self._limiters[key]

    def metrics(self) -> dict[str, dict]:
        return {key: limiter.metrics.as_dict() for key, limiter in self._limiters.items()}
