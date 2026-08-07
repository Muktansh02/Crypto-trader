from __future__ import annotations

import time

from app.forecasting.cache import CacheKey, InferenceCache
from app.forecasting.schema import (
    Forecast,
    ForecastHorizon,
    ForecastMetadata,
    ForecastStatus,
)

_METADATA = ForecastMetadata(
    model_id="test-model",
    model_version="1.0",
    model_library_version="n/a",
    supported_horizons=(ForecastHorizon.H1,),
    provides_quantiles=False,
    provides_direction_probability=False,
    is_baseline=True,
    required_context_length=1,
)


def _key(**overrides) -> CacheKey:
    defaults = dict(
        market="BTC-USDT",
        input_data_timestamp="t0",
        horizon=ForecastHorizon.H1,
        model_id="test-model",
        model_version="1.0",
        feature_version="v1",
    )
    defaults.update(overrides)
    return CacheKey(**defaults)


def _forecast() -> Forecast:
    return Forecast(
        market="BTC-USDT",
        horizon=ForecastHorizon.H1,
        status=ForecastStatus.REJECTED_DATA_QUALITY,
        model=_METADATA,
    )


def test_cache_miss_returns_none():
    cache = InferenceCache(ttl_seconds=60)
    assert cache.get(_key()) is None


def test_cache_hit_returns_stored_forecast():
    cache = InferenceCache(ttl_seconds=60)
    key = _key()
    forecast = _forecast()
    cache.put(key, forecast)
    assert cache.get(key) is forecast
    assert len(cache) == 1


def test_cache_different_keys_are_independent():
    cache = InferenceCache(ttl_seconds=60)
    cache.put(_key(market="BTC-USDT"), _forecast())
    assert cache.get(_key(market="ETH-USDT")) is None


def test_cache_expires_after_ttl():
    cache = InferenceCache(ttl_seconds=0.01)
    key = _key()
    cache.put(key, _forecast())
    time.sleep(0.05)
    assert cache.get(key) is None
    assert len(cache) == 0


def test_cache_clear_empties_store():
    cache = InferenceCache(ttl_seconds=60)
    cache.put(_key(), _forecast())
    cache.clear()
    assert len(cache) == 0
