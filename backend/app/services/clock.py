"""Server-time / clock-skew monitoring.

All internal timestamps are UTC (ARCHITECTURE.md, task spec "Timestamp
Handling"). `ClockSkewMonitor` tracks the delta between the exchange's
reported server time and the local wall clock so callers can detect drift
that would otherwise silently corrupt candle/orderbook timestamp validation.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass


@dataclass
class ClockSkewSample:
    local_time: dt.datetime
    server_time: dt.datetime

    @property
    def skew_seconds(self) -> float:
        return (self.local_time - self.server_time).total_seconds()


class ClockSkewMonitor:
    def __init__(self, warn_threshold_seconds: float = 5.0):
        self.warn_threshold_seconds = warn_threshold_seconds
        self._last_sample: ClockSkewSample | None = None

    def record(self, server_time: dt.datetime) -> ClockSkewSample:
        sample = ClockSkewSample(local_time=dt.datetime.now(dt.UTC), server_time=server_time)
        self._last_sample = sample
        return sample

    @property
    def last_skew_seconds(self) -> float | None:
        return self._last_sample.skew_seconds if self._last_sample else None

    @property
    def is_skewed(self) -> bool:
        skew = self.last_skew_seconds
        return skew is not None and abs(skew) > self.warn_threshold_seconds
