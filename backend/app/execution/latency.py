"""Configurable simulated latency (task spec §"Latency").

Purpose: prevent unrealistically perfect demo results — a real order always
has *some* delay between decision and exchange acknowledgement/fill, during
which price can move. This module only decides *how much* simulated time
passes; callers (`market_simulator.py`) are responsible for actually
re-sampling price/book state after the delay when driven by a live feed, or
documenting that backtest/replay mode applies latency as a fixed bar-offset
approximation instead of a sub-bar re-sample (see `replay.py`).
"""

from __future__ import annotations

import random
from dataclasses import dataclass

# Common presets named directly from the task spec's example values.
PRESET_LATENCIES_MS = {
    "none": 0,
    "fast": 50,
    "typical": 100,
    "slow": 250,
    "degraded": 500,
    "very_degraded": 1000,
}


@dataclass(frozen=True)
class LatencyModel:
    fixed_ms: int = 0
    jitter_ms: int = 0  # additional uniform random jitter, added on top of fixed_ms

    def __post_init__(self) -> None:
        if self.fixed_ms < 0 or self.jitter_ms < 0:
            raise ValueError("latency values must be non-negative")

    def sample_ms(self, rng: random.Random | None = None) -> int:
        if not self.jitter_ms:
            return self.fixed_ms
        jitter = (
            rng.randint(0, self.jitter_ms) if rng is not None else random.randint(0, self.jitter_ms)
        )
        return self.fixed_ms + jitter

    @classmethod
    def from_preset(cls, name: str, *, jitter_ms: int = 0) -> LatencyModel:
        if name not in PRESET_LATENCIES_MS:
            raise ValueError(f"unknown latency preset: {name}")
        return cls(fixed_ms=PRESET_LATENCIES_MS[name], jitter_ms=jitter_ms)
