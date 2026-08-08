from __future__ import annotations

import datetime as dt

import pytest

from app.domain.market import Candle as DomainCandle
from app.domain.market import CandleInterval
from app.forecasting.market_data_adapter import (
    UnsupportedIntervalError,
    interval_to_timeframe,
    to_market_data_window,
    to_strategy_candle,
)
from app.strategies.market_types import Timeframe


def _candle(interval: CandleInterval, *, close_time=None) -> DomainCandle:
    open_time = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    return DomainCandle(
        exchange="mock",
        symbol="BTC-USDT",
        interval=interval,
        open_time=open_time,
        close_time=close_time,
        open=100.0,
        high=101.0,
        low=99.0,
        close=100.5,
        volume=10.0,
    )


@pytest.mark.parametrize(
    "domain_interval,expected",
    [
        (CandleInterval.ONE_MINUTE, Timeframe.M1),
        (CandleInterval.FIVE_MINUTES, Timeframe.M5),
        (CandleInterval.FIFTEEN_MINUTES, Timeframe.M15),
        (CandleInterval.ONE_HOUR, Timeframe.H1),
        (CandleInterval.FOUR_HOURS, Timeframe.H4),
        (CandleInterval.ONE_DAY, Timeframe.D1),
    ],
)
def test_interval_to_timeframe_supported_mappings(domain_interval, expected):
    assert interval_to_timeframe(domain_interval) == expected


@pytest.mark.parametrize(
    "unsupported_interval",
    [
        CandleInterval.THIRTY_MINUTES,
        CandleInterval.TWO_HOURS,
        CandleInterval.SIX_HOURS,
        CandleInterval.EIGHT_HOURS,
        CandleInterval.TWELVE_HOURS,
        CandleInterval.THREE_DAYS,
        CandleInterval.ONE_WEEK,
        CandleInterval.ONE_MONTH,
    ],
)
def test_interval_to_timeframe_rejects_unsupported(unsupported_interval):
    with pytest.raises(UnsupportedIntervalError):
        interval_to_timeframe(unsupported_interval)


def test_to_strategy_candle_converts_decimal_to_float_and_preserves_values():
    candle = _candle(CandleInterval.ONE_HOUR)
    converted = to_strategy_candle(candle)
    assert converted.market == "BTC-USDT"
    assert converted.timeframe == Timeframe.H1
    assert converted.open == pytest.approx(100.0)
    assert converted.close == pytest.approx(100.5)
    assert isinstance(converted.open, float)


def test_to_strategy_candle_derives_close_time_when_missing():
    candle = _candle(CandleInterval.ONE_HOUR, close_time=None)
    converted = to_strategy_candle(candle)
    assert converted.close_time == candle.open_time + dt.timedelta(hours=1)


def test_to_strategy_candle_uses_explicit_close_time_when_present():
    open_time = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    explicit_close = open_time + dt.timedelta(minutes=45)
    candle = _candle(CandleInterval.ONE_HOUR, close_time=explicit_close)
    converted = to_strategy_candle(candle)
    assert converted.close_time == explicit_close


def test_to_market_data_window_defaults_as_of_to_last_close():
    base = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    candles = [
        DomainCandle(
            exchange="mock",
            symbol="BTC-USDT",
            interval=CandleInterval.ONE_HOUR,
            open_time=base + dt.timedelta(hours=i),
            close_time=base + dt.timedelta(hours=i + 1),
            open=100.0,
            high=101.0,
            low=99.0,
            close=100.0,
            volume=1.0,
        )
        for i in range(5)
    ]
    window = to_market_data_window(candles)
    assert window.as_of == candles[-1].close_time
    assert len(window.candles) == 5
    assert window.market == "BTC-USDT"
    assert window.timeframe == Timeframe.H1


def test_to_market_data_window_rejects_empty_list():
    with pytest.raises(ValueError, match="must not be empty"):
        to_market_data_window([])
