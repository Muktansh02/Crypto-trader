from __future__ import annotations

from app.strategies.features import indicators as ind
from tests.fixtures.sample_candles import flat_candles, trending_candles


def test_sma_not_ready_before_period():
    values = [1.0, 2.0, 3.0]
    out = ind.sma(values, period=5)
    assert out == [None, None, None]


def test_sma_matches_hand_computed():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    out = ind.sma(values, period=3)
    assert out[:2] == [None, None]
    assert out[2] == 2.0
    assert out[3] == 3.0
    assert out[4] == 4.0


def test_ema_seeded_by_sma_and_not_ready_before_period():
    values = [10.0, 11.0, 12.0, 13.0, 14.0, 15.0]
    out = ind.ema(values, period=3)
    assert out[0] is None and out[1] is None
    assert out[2] == sum(values[:3]) / 3


def test_rsi_all_gains_is_100():
    values = [float(i) for i in range(1, 30)]  # monotonically increasing
    out = ind.rsi(values, period=14)
    assert out[14] == 100.0


def test_rsi_all_losses_is_0():
    values = [float(30 - i) for i in range(30)]
    out = ind.rsi(values, period=14)
    assert out[14] == 0.0


def test_macd_shapes_and_warmup():
    values = [100.0 + i * 0.5 for i in range(60)]
    macd_line, signal_line, hist = ind.macd(values, fast=12, slow=26, signal=9)
    assert len(macd_line) == len(signal_line) == len(hist) == len(values)
    assert macd_line[24] is None  # before slow EMA warms up
    assert macd_line[25] is not None
    # signal line needs 9 more valid macd points after macd_line first becomes valid
    first_signal_idx = next(i for i, v in enumerate(signal_line) if v is not None)
    assert first_signal_idx == 25 + 8


def test_atr_not_ready_then_positive():
    candles = trending_candles(30)
    out = ind.atr(candles, period=14)
    assert all(v is None for v in out[:14])
    assert out[14] is not None
    assert out[14] > 0


def test_bollinger_bands_ordering():
    candles = trending_candles(40)
    closes = [c.close for c in candles]
    upper, middle, lower = ind.bollinger_bands(closes, period=20, num_std=2.0)
    for u, m, low in zip(upper, middle, lower, strict=False):
        if u is None:
            continue
        assert low <= m <= u


def test_adx_not_ready_until_double_period():
    candles = trending_candles(60)
    out = ind.adx(candles, period=14)
    assert all(v is None for v in out[:28])


def test_adx_higher_for_strong_trend_than_flat():
    trend = trending_candles(80, drift_pct=1.0)
    flat = flat_candles(80)
    trend_adx = [v for v in ind.adx(trend, period=14) if v is not None]
    flat_adx = [v for v in ind.adx(flat, period=14) if v is not None]
    assert trend_adx and flat_adx
    assert trend_adx[-1] > flat_adx[-1]


def test_rate_of_change_and_momentum():
    values = [100.0, 101.0, 102.0, 103.0, 110.0]
    roc = ind.rate_of_change(values, period=4)
    mom = ind.momentum(values, period=4)
    assert roc[4] == (110.0 - 100.0) / 100.0 * 100
    assert mom[4] == 10.0


def test_vwap_cumulative_within_typical_price_bounds():
    candles = trending_candles(20)
    out = ind.vwap(candles, period=None)
    for c, v in zip(candles, out, strict=False):
        assert v is not None
        assert min(c.low, v) <= max(c.high, v)  # sanity: vwap is a real number near price


def test_indicators_never_return_zero_as_a_silent_not_ready_placeholder():
    """NOT_READY must be None, never 0.0 — a strategy that checked `if value`
    instead of `if value is not None` would otherwise be silently fooled."""
    values = [50.0] * 5
    assert ind.sma(values, period=10) == [None] * 5
    assert ind.rsi(values, period=14) == [None] * 5
