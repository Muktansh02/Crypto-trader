"""Model registry: lazy-loaded, cached `ForecastModel` singletons.

"Avoid loading the same model multiple times" (task instructions) — a
model is instantiated and `initialize()`d at most once per process, on
first request for that `model_id`, guarded by a lock so concurrent
requests don't double-initialize. `shutdown_all()` supports graceful
shutdown.
"""

from __future__ import annotations

import threading
from collections.abc import Callable

from app.forecasting.health import ModelHealthTracker, get_default_tracker
from app.forecasting.interface import ForecastModel


class UnknownModelError(Exception):
    pass


class ForecastModelRegistry:
    def __init__(self, *, health_tracker: ModelHealthTracker | None = None) -> None:
        self._factories: dict[str, Callable[[], ForecastModel]] = {}
        self._instances: dict[str, ForecastModel] = {}
        self._lock = threading.Lock()
        self._health = health_tracker or get_default_tracker()
        self._default_model_id: str | None = None

    def register(
        self, model_id: str, factory: Callable[[], ForecastModel], *, is_default: bool = False
    ) -> None:
        with self._lock:
            self._factories[model_id] = factory
            if is_default or self._default_model_id is None:
                self._default_model_id = model_id

    def available_model_ids(self) -> list[str]:
        with self._lock:
            return list(self._factories)

    @property
    def default_model_id(self) -> str:
        with self._lock:
            if self._default_model_id is None:
                raise UnknownModelError("no models registered")
            return self._default_model_id

    def get(self, model_id: str | None = None) -> ForecastModel:
        resolved_id = model_id or self.default_model_id
        with self._lock:
            if resolved_id in self._instances:
                return self._instances[resolved_id]
            if resolved_id not in self._factories:
                raise UnknownModelError(
                    f"unknown model_id {resolved_id!r}: {list(self._factories)}"
                )
            instance = self._factories[resolved_id]()
            instance.initialize()
            self._instances[resolved_id] = instance
            self._health.record_loaded(resolved_id)
            return instance

    def health_snapshot(self) -> dict[str, dict[str, object]]:
        return {model_id: health.as_dict() for model_id, health in self._health.all().items()}

    def shutdown_all(self) -> None:
        with self._lock:
            for instance in self._instances.values():
                instance.shutdown()
            self._instances.clear()


def build_default_registry() -> ForecastModelRegistry:
    """Registers all baseline models plus the selected pre-trained model
    (Chronos-Bolt — see docs/model-selection.md). The Chronos import is
    deferred to the factory closure so the registry itself (and anything
    that merely imports this module) never requires `chronos`/`torch` to
    be installed — only actually requesting that model_id does."""
    from app.forecasting.baselines import BaselineForecastModel

    registry = ForecastModelRegistry()
    for baseline_id in ("naive", "drift", "moving-average", "ses"):

        def _baseline_factory(bid: str = baseline_id) -> ForecastModel:
            return BaselineForecastModel(bid)

        registry.register(f"baseline-{baseline_id}", _baseline_factory)

    def _chronos_factory() -> ForecastModel:
        from app.forecasting.chronos_model import ChronosBoltForecastModel

        return ChronosBoltForecastModel()

    registry.register("chronos-bolt-small", _chronos_factory, is_default=True)
    return registry


_default_registry: ForecastModelRegistry | None = None
_default_registry_lock = threading.Lock()


def get_default_registry() -> ForecastModelRegistry:
    global _default_registry
    with _default_registry_lock:
        if _default_registry is None:
            _default_registry = build_default_registry()
        return _default_registry
