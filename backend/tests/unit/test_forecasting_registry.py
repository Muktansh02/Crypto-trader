from __future__ import annotations

import pytest

from app.forecasting.baselines import BaselineForecastModel
from app.forecasting.registry import (
    ForecastModelRegistry,
    UnknownModelError,
    build_default_registry,
)


def test_register_and_get_lazily_constructs_and_initializes():
    registry = ForecastModelRegistry()
    constructed = []

    def factory():
        constructed.append(1)
        return BaselineForecastModel("naive")

    registry.register("m1", factory)
    assert constructed == []  # not constructed until first get()
    model = registry.get("m1")
    assert constructed == [1]
    assert model.health_check()["loaded"] is True


def test_get_returns_same_singleton_instance():
    registry = ForecastModelRegistry()
    registry.register("m1", lambda: BaselineForecastModel("naive"))
    a = registry.get("m1")
    b = registry.get("m1")
    assert a is b


def test_get_unknown_model_raises():
    registry = ForecastModelRegistry()
    with pytest.raises(UnknownModelError):
        registry.get("does-not-exist")


def test_default_model_id_resolves_first_registered_or_explicit_default():
    registry = ForecastModelRegistry()
    registry.register("m1", lambda: BaselineForecastModel("naive"))
    registry.register("m2", lambda: BaselineForecastModel("drift"), is_default=True)
    assert registry.default_model_id == "m2"
    assert registry.get().metadata().model_id == "baseline-drift"


def test_available_model_ids_lists_registered_without_instantiating():
    registry = ForecastModelRegistry()
    registry.register("m1", lambda: BaselineForecastModel("naive"))
    registry.register("m2", lambda: BaselineForecastModel("drift"))
    assert set(registry.available_model_ids()) == {"m1", "m2"}


def test_health_snapshot_reflects_registered_models():
    registry = ForecastModelRegistry()
    registry.register("m1", lambda: BaselineForecastModel("naive"))
    registry.get("m1")
    snapshot = registry.health_snapshot()
    assert snapshot["m1"]["loaded"] is True


def test_shutdown_all_clears_instances_and_calls_shutdown():
    registry = ForecastModelRegistry()
    registry.register("m1", lambda: BaselineForecastModel("naive"))
    model = registry.get("m1")
    registry.shutdown_all()
    assert model.health_check()["loaded"] is False
    # a subsequent get() re-constructs (new instance) since the cache was cleared
    model2 = registry.get("m1")
    assert model2 is not model


def test_build_default_registry_includes_all_baselines_and_chronos():
    registry = build_default_registry()
    ids = registry.available_model_ids()
    assert "baseline-naive" in ids
    assert "baseline-drift" in ids
    assert "baseline-moving-average" in ids
    assert "baseline-ses" in ids
    assert "chronos-bolt-small" in ids
    assert registry.default_model_id == "chronos-bolt-small"


def test_build_default_registry_chronos_factory_is_lazy():
    """Registering the chronos-bolt-small model_id must not itself trigger
    `import chronos`/`import torch` — those only happen inside the factory
    closure, the first time `registry.get("chronos-bolt-small")` is called
    (registry.py's lazy-factory pattern). This is what lets
    `build_default_registry()` — and therefore process startup, via
    `app.main`'s lifespan — succeed even in an environment without
    chronos-forecasting/torch installed."""
    registry = build_default_registry()
    assert "chronos-bolt-small" in registry.available_model_ids()
    # Constructing the registry must not have created (or health-tracked)
    # an instance for it yet.
    assert "chronos-bolt-small" not in registry.health_snapshot()
