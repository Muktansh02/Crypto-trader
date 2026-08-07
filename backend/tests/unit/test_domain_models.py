from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.core.security import mask_secret
from app.domain.market import Candle, CandleInterval, OrderBookLevel, Ticker, Trade


def test_candle_rejects_high_below_low():
    with pytest.raises(ValidationError):
        Candle(
            exchange="coindcx",
            symbol="BTC-INR",
            interval=CandleInterval.ONE_HOUR,
            open_time=dt.datetime.now(dt.UTC),
            open=Decimal(100),
            high=Decimal(90),
            low=Decimal(95),
            close=Decimal(92),
        )


def test_candle_rejects_negative_volume():
    with pytest.raises(ValidationError):
        Candle(
            exchange="coindcx",
            symbol="BTC-INR",
            interval=CandleInterval.ONE_HOUR,
            open_time=dt.datetime.now(dt.UTC),
            open=Decimal(100),
            high=Decimal(110),
            low=Decimal(90),
            close=Decimal(105),
            volume=Decimal(-1),
        )


def test_candle_naive_datetime_is_coerced_to_utc():
    candle = Candle(
        exchange="coindcx",
        symbol="BTC-INR",
        interval=CandleInterval.ONE_HOUR,
        open_time=dt.datetime(2026, 1, 1, 12, 0, 0),
        open=Decimal(100),
        high=Decimal(110),
        low=Decimal(90),
        close=Decimal(105),
    )
    assert candle.open_time.tzinfo == dt.UTC


def test_ticker_rejects_non_positive_price():
    with pytest.raises(ValidationError):
        Ticker(
            exchange="coindcx",
            symbol="BTC-INR",
            last_price=Decimal(0),
            timestamp=dt.datetime.now(dt.UTC),
        )


def test_trade_rejects_zero_quantity():
    with pytest.raises(ValidationError):
        Trade(
            exchange="coindcx",
            symbol="BTC-INR",
            trade_id="1",
            price=Decimal(100),
            quantity=Decimal(0),
            timestamp=dt.datetime.now(dt.UTC),
        )


def test_orderbook_level_rejects_negative_quantity():
    with pytest.raises(ValidationError):
        OrderBookLevel(price=Decimal(100), quantity=Decimal(-1))


def test_orderbook_level_allows_zero_quantity_for_deletions():
    level = OrderBookLevel(price=Decimal(100), quantity=Decimal(0))
    assert level.quantity == 0


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, ""),
        ("", ""),
        ("abcd", "****"),
        ("abcdefgh", "abcd****"),
    ],
)
def test_mask_secret(value, expected):
    assert mask_secret(value) == expected
