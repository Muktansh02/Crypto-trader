from __future__ import annotations

import datetime as dt

import httpx
import pytest
import respx

from app.core.config import Settings
from app.domain.market import CandleInterval
from app.exchanges.coindcx.provider import CoinDCXProvider

MARKETS_DETAILS = [
    {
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
]

TICKER_ROWS = [
    {
        "market": "BTCINR",
        "change_24_hour": "1.2",
        "high": "6600000",
        "low": "6400000",
        "volume": "12.5",
        "last_price": "6500000",
        "bid": "6499000",
        "ask": "6501000",
        "timestamp": 1700000000000,
    }
]


def _settings() -> Settings:
    return Settings(
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
        JWT_SECRET_KEY="x",
        CREDENTIAL_VAULT_MASTER_KEY="y",
        COINDCX_MAX_RETRIES=0,
    )


@pytest.mark.asyncio
@respx.mock
async def test_get_markets_public_connectivity():
    respx.get("https://api.coindcx.com/exchange/v1/markets_details").mock(
        return_value=httpx.Response(200, json=MARKETS_DETAILS)
    )
    provider = CoinDCXProvider(_settings())
    try:
        markets = await provider.get_markets()
    finally:
        await provider.aclose()
    assert len(markets) == 1
    assert markets[0].symbol == "BTC-INR"

    status = await provider.get_connection_status()
    assert status.rest_state.value == "connected"


@pytest.mark.asyncio
@respx.mock
async def test_get_ticker_matches_market_by_native_name():
    respx.get("https://api.coindcx.com/exchange/v1/markets_details").mock(
        return_value=httpx.Response(200, json=MARKETS_DETAILS)
    )
    respx.get("https://api.coindcx.com/exchange/ticker").mock(
        return_value=httpx.Response(200, json=TICKER_ROWS)
    )
    provider = CoinDCXProvider(_settings())
    try:
        ticker = await provider.get_ticker("BTC-INR")
    finally:
        await provider.aclose()
    assert ticker.last_price == 6500000


@pytest.mark.asyncio
@respx.mock
async def test_get_candles_public_endpoint():
    respx.get("https://api.coindcx.com/exchange/v1/markets_details").mock(
        return_value=httpx.Response(200, json=MARKETS_DETAILS)
    )
    respx.get("https://public.coindcx.com/market_data/candles").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "time": 1700000000000,
                    "open": "100",
                    "high": "110",
                    "low": "90",
                    "close": "105",
                    "volume": "1",
                },
                {
                    "time": 1700003600000,
                    "open": "105",
                    "high": "115",
                    "low": "95",
                    "close": "110",
                    "volume": "2",
                },
            ],
        )
    )
    provider = CoinDCXProvider(_settings())
    try:
        now = dt.datetime.now(dt.UTC)
        candles = await provider.get_candles(
            "BTC-INR", CandleInterval.ONE_HOUR, now - dt.timedelta(hours=2), now
        )
    finally:
        await provider.aclose()
    assert len(candles) == 2
    assert candles[0].open_time < candles[1].open_time


@pytest.mark.asyncio
@respx.mock
async def test_get_order_book_public_endpoint():
    respx.get("https://api.coindcx.com/exchange/v1/markets_details").mock(
        return_value=httpx.Response(200, json=MARKETS_DETAILS)
    )
    respx.get("https://public.coindcx.com/market_data/orderbook").mock(
        return_value=httpx.Response(
            200, json={"bids": {"100": "1"}, "asks": {"101": "1"}, "timestamp": 1700000000000}
        )
    )
    provider = CoinDCXProvider(_settings())
    try:
        book = await provider.get_order_book("BTC-INR")
    finally:
        await provider.aclose()
    assert book.bids[0].price == 100


@pytest.mark.asyncio
@respx.mock
async def test_authenticated_account_info_sends_signed_headers():
    respx.get("https://api.coindcx.com/exchange/v1/markets_details").mock(
        return_value=httpx.Response(200, json=MARKETS_DETAILS)
    )
    captured_headers = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(request.headers)
        return httpx.Response(
            200, json={"coindcx_id": "abc", "email": "trader@example.com", "status": "active"}
        )

    respx.post("https://api.coindcx.com/exchange/v1/users/info").mock(side_effect=handler)

    provider = CoinDCXProvider(_settings(), api_key="my-key", api_secret="my-secret")
    try:
        account = await provider.get_account_info()
    finally:
        await provider.aclose()

    assert account.account_id == "abc"
    assert captured_headers["x-auth-apikey"] == "my-key"
    assert "x-auth-signature" in captured_headers
    assert "my-secret" not in str(captured_headers)


@pytest.mark.asyncio
async def test_account_info_without_credentials_raises_authentication_error():
    from app.domain.errors import AuthenticationError

    provider = CoinDCXProvider(_settings())
    try:
        with pytest.raises(AuthenticationError):
            await provider.get_account_info()
    finally:
        await provider.aclose()


@pytest.mark.asyncio
@respx.mock
async def test_get_balances_maps_fields():
    respx.post("https://api.coindcx.com/exchange/v1/users/balances").mock(
        return_value=httpx.Response(
            200, json=[{"currency": "usdt", "balance": "100.5", "locked_balance": "0"}]
        )
    )
    provider = CoinDCXProvider(_settings(), api_key="k", api_secret="s")
    try:
        balances = await provider.get_balances()
    finally:
        await provider.aclose()
    assert balances[0].currency == "USDT"
    assert balances[0].available == 100.5


@pytest.mark.asyncio
@respx.mock
async def test_unknown_market_raises_market_not_found():
    from app.domain.errors import MarketNotFoundError

    respx.get("https://api.coindcx.com/exchange/v1/markets_details").mock(
        return_value=httpx.Response(200, json=MARKETS_DETAILS)
    )
    provider = CoinDCXProvider(_settings())
    try:
        with pytest.raises(MarketNotFoundError):
            await provider.get_market_details("DOES-NOTEXIST")
    finally:
        await provider.aclose()
