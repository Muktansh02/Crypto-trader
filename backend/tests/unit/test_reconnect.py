from __future__ import annotations

import random

import pytest

from app.services.reconnect import ReconnectPolicy


def test_delay_grows_exponentially_and_caps():
    policy = ReconnectPolicy(base_delay_seconds=1.0, max_delay_seconds=10.0, jitter_ratio=0.0)
    rng = random.Random(0)
    assert policy.delay_for_attempt(1, rng=rng) == pytest.approx(1.0)
    assert policy.delay_for_attempt(2, rng=rng) == pytest.approx(2.0)
    assert policy.delay_for_attempt(3, rng=rng) == pytest.approx(4.0)
    assert policy.delay_for_attempt(10, rng=rng) == pytest.approx(10.0)  # capped


def test_jitter_stays_within_bounds():
    policy = ReconnectPolicy(base_delay_seconds=2.0, max_delay_seconds=100.0, jitter_ratio=0.5)
    rng = random.Random(42)
    for attempt in range(1, 6):
        delay = policy.delay_for_attempt(attempt, rng=rng)
        base = min(100.0, 2.0 * (2 ** (attempt - 1)))
        assert base * 0.5 <= delay <= base * 1.5


def test_attempt_must_be_positive():
    policy = ReconnectPolicy()
    with pytest.raises(ValueError):
        policy.delay_for_attempt(0)


def test_exhausted_respects_max_attempts():
    policy = ReconnectPolicy(max_attempts=3)
    assert not policy.exhausted(3)
    assert policy.exhausted(4)


def test_no_max_attempts_never_exhausted():
    policy = ReconnectPolicy()
    assert not policy.exhausted(10_000)


def test_rejects_invalid_construction():
    with pytest.raises(ValueError):
        ReconnectPolicy(base_delay_seconds=0)
    with pytest.raises(ValueError):
        ReconnectPolicy(jitter_ratio=1.5)
