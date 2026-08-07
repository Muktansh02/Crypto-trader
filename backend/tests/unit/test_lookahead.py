"""CRITICAL: automated leakage detection.

Per CLAUDE.md's task instructions, look-ahead protection is non-negotiable.
These tests verify it two ways:
  1. Structural: `MarketDataWindow` refuses to hold a candle whose close_time
     is after the window's `as_of`.
  2. Prefix-stability: every indicator's value at index i, computed from a
     series truncated at some length >= i+1, is identical no matter how much
     *more* data follows — i.e. index i never depends on index > i.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.strategies.features import indicators as ind
from app.strategies.market_types import MarketDataWindow
from tests.fixtures.sample_candles import trending_candles


def test_market_data_window_rejects_candle_after_as_of():
    candles = trending_candles(10)
    with pytest.raises(ValidationError, match="look-ahead"):
        MarketDataWindow(
            market=candles[0].market,
            timeframe=candles[0].timeframe,
            as_of=candles[-2].close_time,  # earlier than the last candle
            candles=tuple(candles),
        )


def test_market_data_window_rejects_non_monotonic_candles():
    candles = trending_candles(10)
    shuffled = (candles[1], candles[0], *candles[2:])
    with pytest.raises(ValidationError, match="increasing"):
        MarketDataWindow(
            market=candles[0].market,
            timeframe=candles[0].timeframe,
            as_of=candles[-1].close_time,
            candles=shuffled,
        )


@pytest.mark.parametrize("period", [5, 14])
def test_sma_prefix_stability(period):
    candles = trending_candles(80)
    closes = [c.close for c in candles]
    full = ind.sma(closes, period)
    for cut in (30, 50, 79):
        truncated = ind.sma(closes[:cut], period)
        assert truncated == full[:cut]


@pytest.mark.parametrize("period", [5, 14])
def test_ema_prefix_stability(period):
    candles = trending_candles(80)
    closes = [c.close for c in candles]
    full = ind.ema(closes, period)
    for cut in (30, 50, 79):
        truncated = ind.ema(closes[:cut], period)
        assert truncated == full[:cut]


def test_rsi_prefix_stability():
    candles = trending_candles(80)
    closes = [c.close for c in candles]
    full = ind.rsi(closes, 14)
    for cut in (30, 50, 79):
        assert ind.rsi(closes[:cut], 14) == full[:cut]


def test_macd_prefix_stability():
    candles = trending_candles(90)
    closes = [c.close for c in candles]
    full_macd, full_signal, full_hist = ind.macd(closes)
    for cut in (40, 60, 89):
        m, s, h = ind.macd(closes[:cut])
        assert m == full_macd[:cut]
        assert s == full_signal[:cut]
        assert h == full_hist[:cut]


def test_atr_prefix_stability():
    candles = trending_candles(80)
    full = ind.atr(candles, 14)
    for cut in (30, 50, 79):
        assert ind.atr(candles[:cut], 14) == full[:cut]


def test_adx_prefix_stability():
    candles = trending_candles(90)
    full = ind.adx(candles, 14)
    for cut in (50, 70, 89):
        assert ind.adx(candles[:cut], 14) == full[:cut]


def test_bollinger_prefix_stability():
    candles = trending_candles(80)
    closes = [c.close for c in candles]
    full_u, full_m, full_l = ind.bollinger_bands(closes, 20)
    for cut in (30, 50, 79):
        u, m, lo = ind.bollinger_bands(closes[:cut], 20)
        assert u == full_u[:cut]
        assert m == full_m[:cut]
        assert lo == full_l[:cut]


def test_vwap_rolling_prefix_stability():
    candles = trending_candles(80)
    full = ind.vwap(candles, period=20)
    for cut in (30, 50, 79):
        assert ind.vwap(candles[:cut], period=20) == full[:cut]


def test_backtest_signal_unaffected_by_mutating_future_candles():
    """Mutating candles *after* the window's cutoff must not change a signal
    computed from that window — proving the window (not the full dataset) is
    the strategy's entire world."""
    from app.strategies.features.pipeline import compute_features
    from tests.fixtures.sample_candles import window_from

    candles = trending_candles(60)
    cut = 40
    window_a = window_from(candles, up_to=cut)
    features_a = compute_features(window_a)

    mutated = list(candles)
    for i in range(cut, len(mutated)):
        c = mutated[i]
        mutated[i] = c.model_copy(
            update={"close": c.close * 5, "high": c.high * 5, "volume": c.volume * 100}
        )
    window_b = window_from(mutated, up_to=cut)
    features_b = compute_features(window_b)

    assert features_a.close == features_b.close
    assert features_a.rsi == features_b.rsi
    assert features_a.atr == features_b.atr
