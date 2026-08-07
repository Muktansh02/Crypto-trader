"""Model health tracking.

Tracked per model_id, updated by `registry.py` around every
initialize/forecast call. Deliberately simple in-process counters — no
external monitoring dependency, per the task instructions not to build "an
overly complex automated retraining system"; this is observability, not
retraining.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime


@dataclass
class ModelHealth:
    model_id: str
    loaded: bool = False
    last_inference_at: datetime | None = None
    last_inference_latency_ms: float | None = None
    forecast_count: int = 0
    failed_forecast_count: int = 0
    data_validation_failure_count: int = 0
    error_count: int = 0
    last_error: str | None = None

    @property
    def healthy(self) -> bool:
        return self.loaded and self.error_count == 0

    def as_dict(self) -> dict[str, object]:
        return {
            "model_id": self.model_id,
            "loaded": self.loaded,
            "healthy": self.healthy,
            "last_inference_at": (
                self.last_inference_at.isoformat() if self.last_inference_at else None
            ),
            "last_inference_latency_ms": self.last_inference_latency_ms,
            "forecast_count": self.forecast_count,
            "failed_forecast_count": self.failed_forecast_count,
            "data_validation_failure_count": self.data_validation_failure_count,
            "error_count": self.error_count,
            "last_error": self.last_error,
        }


class ModelHealthTracker:
    """Thread-safe registry of `ModelHealth` keyed by model_id."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._health: dict[str, ModelHealth] = {}

    def _get_or_create(self, model_id: str) -> ModelHealth:
        if model_id not in self._health:
            self._health[model_id] = ModelHealth(model_id=model_id)
        return self._health[model_id]

    def record_loaded(self, model_id: str) -> None:
        with self._lock:
            self._get_or_create(model_id).loaded = True

    def record_forecast_success(self, model_id: str, latency_ms: float, at: datetime) -> None:
        with self._lock:
            health = self._get_or_create(model_id)
            health.forecast_count += 1
            health.last_inference_latency_ms = latency_ms
            health.last_inference_at = at

    def record_forecast_failure(self, model_id: str, error: str) -> None:
        with self._lock:
            health = self._get_or_create(model_id)
            health.failed_forecast_count += 1
            health.error_count += 1
            health.last_error = error

    def record_data_validation_failure(self, model_id: str) -> None:
        with self._lock:
            self._get_or_create(model_id).data_validation_failure_count += 1

    def get(self, model_id: str) -> ModelHealth:
        with self._lock:
            return self._get_or_create(model_id)

    def all(self) -> dict[str, ModelHealth]:
        with self._lock:
            return dict(self._health)


_default_tracker: ModelHealthTracker | None = None
_default_tracker_lock = threading.Lock()


def get_default_tracker() -> ModelHealthTracker:
    global _default_tracker
    with _default_tracker_lock:
        if _default_tracker is None:
            _default_tracker = ModelHealthTracker()
        return _default_tracker
