from __future__ import annotations

import datetime as dt

import pytest

from app.domain.errors import AuthenticationError, DataValidationError, ExchangeError, NetworkError
from app.domain.errors import RateLimitError as ExchangeRateLimitError
from app.domain.market import CandleInterval
from app.exchanges.mock.provider import MockExchangeProvider


@pytest.mark.asyncio
async def test_full_read_only_surface_happy_path():
    provider = MockExchangeProvider()
    markets = await provider.get_markets()
    assert len(markets) >= 2
    symbol = markets[0].symbol

    market = await provider.get_market_details(symbol)
    assert market.symbol == symbol

    ticker = await provider.get_ticker(symbol)
    assert ticker.last_price > 0

    tickers = await provider.get_tickers()
    assert len(tickers) == len(markets)

    book = await provider.get_order_book(symbol, depth=5)
    assert len(book.bids) <= 5
    assert book.bids[0].price > book.bids[-1].price  # descending

    trades = await provider.get_recent_trades(symbol, limit=5)
    assert len(trades) == 5

    now = dt.datetime.now(dt.UTC)
    candles = await provider.get_candles(
        symbol, CandleInterval.ONE_HOUR, now - dt.timedelta(hours=5), now
    )
    assert len(candles) > 0

    account = await provider.get_account_info()
    assert account.exchange == "mock"

    balances = await provider.get_balances()
    assert len(balances) > 0

    status = await provider.get_connection_status()
    assert status.exchange == "mock"

    server_time = await provider.get_server_time()
    assert server_time.tzinfo is not None


@pytest.mark.asyncio
async def test_unknown_market_raises_market_not_found():
    from app.domain.errors import MarketNotFoundError

    provider = MockExchangeProvider()
    with pytest.raises(MarketNotFoundError):
        await provider.get_market_details("NOPE-NOPE")


@pytest.mark.asyncio
async def test_simulated_connection_failure():
    provider = MockExchangeProvider()
    provider.simulate_connection_failure = True
    with pytest.raises(NetworkError):
        await provider.get_markets()


@pytest.mark.asyncio
async def test_simulated_rate_limit():
    provider = MockExchangeProvider()
    provider.simulate_rate_limit = True
    with pytest.raises(ExchangeRateLimitError):
        await provider.get_ticker("BTC-USDT")


@pytest.mark.asyncio
async def test_simulated_malformed_response_on_orderbook():
    provider = MockExchangeProvider()
    provider.simulate_malformed_response = True
    with pytest.raises((DataValidationError, ExchangeError)):
        await provider.get_order_book("BTC-USDT")


@pytest.mark.asyncio
async def test_no_credentials_blocks_account_endpoints():
    provider = MockExchangeProvider(has_credentials=False)
    with pytest.raises(AuthenticationError):
        await provider.get_account_info()
    with pytest.raises(AuthenticationError):
        await provider.get_balances()


@pytest.mark.asyncio
async def test_reset_failure_modes():
    provider = MockExchangeProvider()
    provider.simulate_connection_failure = True
    provider.simulate_rate_limit = True
    provider.reset_failure_modes()
    markets = await provider.get_markets()
    assert markets
