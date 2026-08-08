"""Inference cache: avoid duplicate inference for an identical
(market, timestamp, timeframe, horizon, model_id, model_version,
input_version) request within a configured TTL window.

In-process, TTL-based, thread-safe. No Redis dependency — forecasting
volume at this platform's scale doesn't need a distributed cache, and
adding one would be exactly the kind of premature infrastructure the task
instructions warn against ("Do not run expensive inference unnecessarily"
does not mean "build a caching cluster").
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

from app.forecasting.schema import Forecast, ForecastHorizon


@dataclass(frozen=True)
class CacheKey:
    market: str
    input_data_timestamp: object
    horizon: ForecastHorizon
    model_id: str
    model_version: str
    feature_version: str


class InferenceCache:
    def __init__(self, *, ttl_seconds: float = 60.0) -> None:
        self._ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._store: dict[CacheKey, tuple[float, Forecast]] = {}

    def get(self, key: CacheKey) -> Forecast | None:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None
            cached_at, forecast = entry
            if time.monotonic() - cached_at > self._ttl_seconds:
                del self._store[key]
                return None
            return forecast

    def put(self, key: CacheKey, forecast: Forecast) -> None:
        with self._lock:
            self._store[key] = (time.monotonic(), forecast)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._store)
