from __future__ import annotations

from datetime import timedelta

from app.strategies.features.pipeline import (
    DataQualityIssue,
    compute_features,
    validate_market_data,
)
from app.strategies.market_types import MarketDataWindow
from tests.fixtures.sample_candles import trending_candles, window_from


def test_compute_features_is_deterministic():
    candles = trending_candles(60)
    window = window_from(candles)
    a = compute_features(window)
    b = compute_features(window)
    assert a.close == b.close
    assert a.rsi == b.rsi
    assert a.macd_line == b.macd_line


def test_feature_set_is_ready_checks_latest_only():
    candles = trending_candles(10)
    window = window_from(candles)
    features = compute_features(window)
    assert not features.is_ready("sma_slow")  # needs 21 bars, only have 10


def test_feature_set_ready_after_warmup():
    candles = trending_candles(60)
    window = window_from(candles)
    features = compute_features(window)
    assert features.is_ready("sma_slow", "rsi", "atr")


def test_validate_market_data_rejects_empty_window():
    candles = trending_candles(30)
    window = window_from(candles, up_to=1)
    result = validate_market_data(window, min_candles=20, max_staleness_seconds=1e9)
    assert not result.ok
    assert result.issue == DataQualityIssue.INSUFFICIENT_HISTORY


def test_validate_market_data_rejects_stale_data():
    candles = trending_candles(30)
    base_window = window_from(candles)
    stale_window = MarketDataWindow(
        market=base_window.market,
        timeframe=base_window.timeframe,
        as_of=base_window.as_of + timedelta(hours=5),
        candles=base_window.candles,
    )
    result = validate_market_data(stale_window, min_candles=5, max_staleness_seconds=60.0)
    assert not result.ok
    assert result.issue == DataQualityIssue.STALE_DATA


def test_validate_market_data_ok_case():
    candles = trending_candles(30)
    window = window_from(candles)
    result = validate_market_data(
        window,
        min_candles=5,
        max_staleness_seconds=(window.as_of - window.candles[0].close_time).total_seconds() + 1,
    )
    assert result.ok
