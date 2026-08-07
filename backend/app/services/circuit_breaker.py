"""A small per-key circuit breaker used by the async HTTP client.

CLOSED -> (consecutive_failures >= threshold) -> OPEN
OPEN -> (cooldown elapsed) -> HALF_OPEN
HALF_OPEN -> (probe succeeds) -> CLOSED
HALF_OPEN -> (probe fails) -> OPEN (cooldown restarts, capped)
"""

from __future__ import annotations

import time
from enum import Enum

from app.domain.errors import CircuitBreakerOpenError


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    def __init__(
        self,
        failure_threshold: int = 5,
        cooldown_seconds: float = 10.0,
        max_cooldown_seconds: float = 120.0,
    ):
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.max_cooldown_seconds = max_cooldown_seconds
        self._state = CircuitState.CLOSED
        self._consecutive_failures = 0
        self._opened_at: float | None = None
        self._current_cooldown = cooldown_seconds

    @property
    def state(self) -> CircuitState:
        if self._state == CircuitState.OPEN and self._opened_at is not None:
            if time.monotonic() - self._opened_at >= self._current_cooldown:
                self._state = CircuitState.HALF_OPEN
        return self._state

    def before_request(self, exchange: str, endpoint: str) -> None:
        if self.state == CircuitState.OPEN:
            raise CircuitBreakerOpenError(
                f"circuit open for {endpoint}, retry after cooldown",
                exchange=exchange,
                details={"endpoint": endpoint},
            )

    def on_success(self) -> None:
        self._consecutive_failures = 0
        self._current_cooldown = self.cooldown_seconds
        self._state = CircuitState.CLOSED
        self._opened_at = None

    def on_failure(self) -> None:
        self._consecutive_failures += 1
        if self._state == CircuitState.HALF_OPEN:
            self._current_cooldown = min(self._current_cooldown * 2, self.max_cooldown_seconds)
            self._state = CircuitState.OPEN
            self._opened_at = time.monotonic()
        elif self._consecutive_failures >= self.failure_threshold:
            self._state = CircuitState.OPEN
            self._opened_at = time.monotonic()
