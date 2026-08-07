from __future__ import annotations

from app.domain.signal import MarketRegime
from app.strategies.features.pipeline import compute_features
from app.strategies.regime import RegimeConfig, detect_regime
from tests.fixtures.sample_candles import (
    flat_candles,
    sideways_candles,
    trending_candles,
    window_from,
)


def test_regime_unknown_before_warmup():
    candles = trending_candles(10)
    features = compute_features(window_from(candles))
    result = detect_regime(features)
    assert result.regime == MarketRegime.UNKNOWN


def test_regime_trending_up_detected():
    candles = trending_candles(120, drift_pct=1.2, seed=1)
    features = compute_features(window_from(candles))
    result = detect_regime(features)
    assert result.regime == MarketRegime.TRENDING_UP


def test_regime_trending_down_detected():
    candles = trending_candles(120, drift_pct=-1.2, seed=1)
    features = compute_features(window_from(candles))
    result = detect_regime(features)
    assert result.regime == MarketRegime.TRENDING_DOWN


def test_regime_low_volatility_flat_market():
    candles = flat_candles(100)
    features = compute_features(window_from(candles))
    result = detect_regime(features)
    assert result.regime == MarketRegime.LOW_VOLATILITY


def test_regime_result_is_independently_testable_without_a_strategy():
    candles = sideways_candles(120)
    features = compute_features(window_from(candles))
    result = detect_regime(features, RegimeConfig(adx_trend_threshold=25.0))
    assert result.regime in {
        MarketRegime.SIDEWAYS,
        MarketRegime.LOW_VOLATILITY,
        MarketRegime.HIGH_VOLATILITY,
    }
    assert result.reason
