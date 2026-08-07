from __future__ import annotations

import time

import pytest

from app.domain.errors import CircuitBreakerOpenError
from app.services.circuit_breaker import CircuitBreaker, CircuitState


def test_opens_after_threshold_failures():
    cb = CircuitBreaker(failure_threshold=3, cooldown_seconds=0.05)
    for _ in range(2):
        cb.on_failure()
    assert cb.state == CircuitState.CLOSED
    cb.on_failure()
    assert cb.state == CircuitState.OPEN


def test_before_request_raises_when_open():
    cb = CircuitBreaker(failure_threshold=1, cooldown_seconds=0.05)
    cb.on_failure()
    with pytest.raises(CircuitBreakerOpenError):
        cb.before_request("coindcx", "/some/path")


def test_transitions_to_half_open_after_cooldown_then_closed_on_success():
    cb = CircuitBreaker(failure_threshold=1, cooldown_seconds=0.02)
    cb.on_failure()
    assert cb.state == CircuitState.OPEN
    time.sleep(0.03)
    assert cb.state == CircuitState.HALF_OPEN
    cb.on_success()
    assert cb.state == CircuitState.CLOSED


def test_half_open_failure_reopens_with_longer_cooldown():
    cb = CircuitBreaker(failure_threshold=1, cooldown_seconds=0.02, max_cooldown_seconds=1.0)
    cb.on_failure()
    time.sleep(0.03)
    assert cb.state == CircuitState.HALF_OPEN
    cb.on_failure()
    assert cb.state == CircuitState.OPEN
    assert cb._current_cooldown > 0.02  # noqa: SLF001 - white-box test of backoff growth


def test_success_resets_failure_count():
    cb = CircuitBreaker(failure_threshold=3, cooldown_seconds=0.05)
    cb.on_failure()
    cb.on_failure()
    cb.on_success()
    cb.on_failure()
    cb.on_failure()
    assert cb.state == CircuitState.CLOSED  # counter was reset by on_success
