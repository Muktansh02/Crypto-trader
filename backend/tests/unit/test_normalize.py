from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.errors import DataValidationError
from app.domain.market import CandleInterval, MarketStatus, TradeSide
from app.exchanges.coindcx.normalize import (
    normalize_candle,
    normalize_market,
    normalize_orderbook,
    normalize_ticker,
    normalize_trade,
)

RAW_MARKET = {
    "coindcx_name": "BTCINR",
    "base_currency_short_name": "BTC",
    "target_currency_short_name": "INR",
    "min_quantity": "0.0001",
    "max_quantity": "10",
    "min_notional": "100",
    "base_currency_precision": 8,
    "target_currency_precision": 2,
    "step": "0.0001",
    "order_types": ["limit_order", "market_order"],
    "symbol": "I-BTC_INR",
    "status": "active",
    "ecode": "I",
}


def test_normalize_market_maps_fields():
    market = normalize_market(RAW_MARKET)
    assert market.exchange == "coindcx"
    assert market.symbol == "BTC-INR"
    assert market.exchange_symbol == "I-BTC_INR"
    assert market.base_currency == "BTC"
    assert market.target_currency == "INR"
    assert market.status == MarketStatus.ACTIVE
    assert market.price_precision == 2
    assert market.quantity_precision == 8
    assert market.extra["coindcx_name"] == "BTCINR"


def test_normalize_market_missing_symbol_raises():
    bad = dict(RAW_MARKET)
    del bad["symbol"]
    del bad["coindcx_name"]
    with pytest.raises(DataValidationError):
        normalize_market(bad)


def test_normalize_ticker_happy_path():
    market = normalize_market(RAW_MARKET)
    raw_ticker = {
        "market": "BTCINR",
        "last_price": "6500000",
        "bid": "6499000",
        "ask": "6501000",
        "high": "6600000",
        "low": "6400000",
        "volume": "12.5",
        "change_24_hour": "1.2",
        "timestamp": 1700000000000,
    }
    ticker = normalize_ticker(raw_ticker, market)
    assert ticker.symbol == "BTC-INR"
    assert ticker.last_price == 6500000
    assert ticker.timestamp.tzinfo is not None


def test_normalize_ticker_negative_price_rejected():
    market = normalize_market(RAW_MARKET)
    raw_ticker = {"last_price": "-1", "timestamp": 1700000000000}
    with pytest.raises(DataValidationError):
        normalize_ticker(raw_ticker, market)


def test_normalize_candle_happy_path():
    raw = {
        "time": 1700000000000,
        "open": "100",
        "high": "110",
        "low": "90",
        "close": "105",
        "volume": "5",
    }
    candle = normalize_candle(raw, symbol="BTC-INR", interval=CandleInterval.ONE_HOUR)
    assert candle.open == 100
    assert candle.high == 110


def test_normalize_candle_impossible_relationship_rejected():
    raw = {
        "time": 1700000000000,
        "open": "100",
        "high": "50",
        "low": "90",
        "close": "105",
        "volume": "5",
    }
    with pytest.raises(DataValidationError):
        normalize_candle(raw, symbol="BTC-INR", interval=CandleInterval.ONE_HOUR)


def test_normalize_candle_missing_field_raises():
    raw = {"time": 1700000000000, "open": "100", "high": "110", "low": "90"}
    with pytest.raises(DataValidationError):
        normalize_candle(raw, symbol="BTC-INR", interval=CandleInterval.ONE_HOUR)


def test_normalize_trade_uses_s_as_symbol_not_side():
    # Confirmed against CoinDCX's official docs (coindcx-official/rest-api):
    # "s" in trade_history responses is the market/pair symbol, not the side.
    raw = {
        "p": "100.5",
        "q": "0.01",
        "s": "BTCINR",
        "T": 1700000000000,
        "m": True,
        "tradeId": "abc123",
    }
    trade = normalize_trade(raw, symbol="BTC-INR")
    assert trade.price == Decimal("100.5")
    assert trade.quantity == Decimal("0.01")
    assert trade.trade_id == "abc123"
    # side is derived from the maker flag, not from "s"
    assert trade.side in (TradeSide.BUY, TradeSide.SELL)


def test_normalize_trade_missing_maker_flag_and_side_is_unknown():
    raw = {"p": "100.5", "q": "0.01", "s": "BTCINR", "T": 1700000000000, "tradeId": "abc123"}
    trade = normalize_trade(raw, symbol="BTC-INR")
    assert trade.side == TradeSide.UNKNOWN


def test_normalize_trade_negative_price_rejected():
    raw = {"p": "-1", "q": "0.01", "T": 1700000000000}
    with pytest.raises(DataValidationError):
        normalize_trade(raw, symbol="BTC-INR")


def test_normalize_orderbook_sorts_levels():
    raw = {
        "bids": {"100": "1", "102": "2", "101": "1.5"},
        "asks": {"105": "1", "103": "2", "104": "1.5"},
        "timestamp": 1700000000000,
    }
    book = normalize_orderbook(raw, symbol="BTC-INR")
    assert [lvl.price for lvl in book.bids] == [102, 101, 100]
    assert [lvl.price for lvl in book.asks] == [103, 104, 105]


def test_normalize_orderbook_negative_quantity_rejected():
    raw = {"bids": {"100": "-1"}, "asks": {}, "timestamp": 1700000000000}
    with pytest.raises(DataValidationError):
        normalize_orderbook(raw, symbol="BTC-INR")
