"""Generic reconnect/backoff policy used by any WebSocket manager.

State machine (task spec §"Reconnection"):
CONNECTED -> DISCONNECTED -> RECONNECTING -> BACKOFF -> (retry) CONNECTED
"""

from __future__ import annotations

import random
from enum import Enum

_default_rng = random.Random()


class ConnectionState(str, Enum):
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    RECONNECTING = "reconnecting"
    BACKOFF = "backoff"


class ReconnectPolicy:
    def __init__(
        self,
        base_delay_seconds: float = 1.0,
        max_delay_seconds: float = 60.0,
        jitter_ratio: float = 0.2,
        max_attempts: int | None = None,
    ):
        if base_delay_seconds <= 0 or max_delay_seconds <= 0:
            raise ValueError("delays must be positive")
        if not (0 <= jitter_ratio < 1):
            raise ValueError("jitter_ratio must be in [0, 1)")
        self.base_delay_seconds = base_delay_seconds
        self.max_delay_seconds = max_delay_seconds
        self.jitter_ratio = jitter_ratio
        self.max_attempts = max_attempts

    def delay_for_attempt(self, attempt: int, *, rng: random.Random | None = None) -> float:
        """`attempt` is 1-indexed (first retry = 1)."""
        if attempt < 1:
            raise ValueError("attempt must be >= 1")
        effective_rng = rng if rng is not None else _default_rng
        base = min(self.max_delay_seconds, self.base_delay_seconds * (2 ** (attempt - 1)))
        jitter_span = base * self.jitter_ratio
        return max(0.0, base + effective_rng.uniform(-jitter_span, jitter_span))

    def exhausted(self, attempt: int) -> bool:
        return self.max_attempts is not None and attempt > self.max_attempts
