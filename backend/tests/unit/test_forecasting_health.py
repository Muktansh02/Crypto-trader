from __future__ import annotations

import datetime as dt

from app.forecasting.health import ModelHealthTracker


def test_new_model_starts_unloaded_and_unhealthy():
    tracker = ModelHealthTracker()
    health = tracker.get("m1")
    assert health.loaded is False
    assert health.healthy is False


def test_record_loaded_marks_healthy():
    tracker = ModelHealthTracker()
    tracker.record_loaded("m1")
    assert tracker.get("m1").healthy is True


def test_record_forecast_success_updates_counters():
    tracker = ModelHealthTracker()
    tracker.record_loaded("m1")
    now = dt.datetime.now(dt.UTC)
    tracker.record_forecast_success("m1", 12.5, now)
    health = tracker.get("m1")
    assert health.forecast_count == 1
    assert health.last_inference_latency_ms == 12.5
    assert health.last_inference_at == now


def test_record_forecast_failure_marks_unhealthy():
    tracker = ModelHealthTracker()
    tracker.record_loaded("m1")
    tracker.record_forecast_failure("m1", "boom")
    health = tracker.get("m1")
    assert health.error_count == 1
    assert health.failed_forecast_count == 1
    assert health.last_error == "boom"
    assert health.healthy is False


def test_record_data_validation_failure():
    tracker = ModelHealthTracker()
    tracker.record_data_validation_failure("m1")
    assert tracker.get("m1").data_validation_failure_count == 1


def test_all_returns_every_tracked_model():
    tracker = ModelHealthTracker()
    tracker.record_loaded("a")
    tracker.record_loaded("b")
    assert set(tracker.all().keys()) == {"a", "b"}


def test_as_dict_is_json_serializable_shape():
    tracker = ModelHealthTracker()
    tracker.record_loaded("m1")
    d = tracker.get("m1").as_dict()
    assert d["model_id"] == "m1"
    assert d["loaded"] is True
    assert isinstance(d["forecast_count"], int)
