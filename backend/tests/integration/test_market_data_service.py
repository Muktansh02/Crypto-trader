from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select

from app.db.models import Candle as CandleRow
from app.db.models import MarketRecord, MarketTrade, OrderBookSnapshot, TickerSnapshot
from app.domain.market import CandleInterval, OrderBook, OrderBookLevel, Trade, TradeSide
from app.exchanges.base import ExchangeReadOnlyClient
from app.exchanges.mock.provider import MockExchangeProvider
from app.services.market_data_service import MarketDataService
from app.services.market_health import MarketHealthTracker


@pytest.fixture
def market_service(session_factory):
    client = ExchangeReadOnlyClient(MockExchangeProvider())
    return MarketDataService(
        client, session_factory, health=MarketHealthTracker(stale_after_seconds=30)
    )


@pytest.mark.asyncio
async def test_ingest_markets_persists_rows(market_service, session_factory):
    count = await market_service.ingest_markets()
    assert count >= 2
    async with session_factory() as session:
        result = await session.execute(select(MarketRecord))
        rows = result.scalars().all()
    assert len(rows) == count


@pytest.mark.asyncio
async def test_ingest_ticker_persists_snapshot_and_updates_health(market_service, session_factory):
    ticker = await market_service.ingest_ticker("BTC-USDT")
    assert ticker.last_price > 0

    health = market_service.health.get("mock", "BTC-USDT", "ticker")
    assert health.last_update_at is not None

    async with session_factory() as session:
        result = await session.execute(select(TickerSnapshot))
        rows = result.scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_ticker_sampling_throttles_db_writes(session_factory):
    client = ExchangeReadOnlyClient(MockExchangeProvider())
    service = MarketDataService(client, session_factory, ticker_sample_interval_seconds=999)
    await service.ingest_ticker("BTC-USDT")
    await service.ingest_ticker("BTC-USDT")  # within sample window, should not add a 2nd row

    async with session_factory() as session:
        result = await session.execute(select(TickerSnapshot))
        rows = result.scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_handle_trade_event_persists_and_dedupes(market_service, session_factory):
    trade = Trade(
        exchange="mock",
        symbol="BTC-USDT",
        trade_id="t1",
        price=100,
        quantity=1,
        side=TradeSide.BUY,
        timestamp=dt.datetime.now(dt.UTC),
    )
    await market_service.handle_trade_event(trade)
    await market_service.handle_trade_event(trade)  # duplicate trade_id, should not double-insert

    async with session_factory() as session:
        result = await session.execute(select(MarketTrade))
        rows = result.scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_handle_candle_event_persists(market_service, session_factory):
    from app.domain.market import Candle

    candle = Candle(
        exchange="mock",
        symbol="BTC-USDT",
        interval=CandleInterval.ONE_HOUR,
        open_time=dt.datetime.now(dt.UTC),
        open=100,
        high=110,
        low=90,
        close=105,
        volume=5,
    )
    await market_service.handle_candle_event(candle)
    async with session_factory() as session:
        result = await session.execute(select(CandleRow))
        rows = result.scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_handle_orderbook_event_updates_state_manager_and_samples(session_factory):
    client = ExchangeReadOnlyClient(MockExchangeProvider())
    service = MarketDataService(client, session_factory, orderbook_sample_interval_seconds=999)
    book = OrderBook(
        exchange="mock",
        symbol="BTC-USDT",
        bids=[OrderBookLevel(price=100, quantity=1)],
        asks=[OrderBookLevel(price=101, quantity=1)],
        timestamp=dt.datetime.now(dt.UTC),
        sequence=1,
        is_snapshot=True,
    )
    await service.handle_orderbook_event(book)

    manager = service.orderbook_manager("BTC-USDT")
    assert manager.current() is not None

    async with session_factory() as session:
        result = await session.execute(select(OrderBookSnapshot))
        rows = result.scalars().all()
    assert len(rows) == 1

    # second event within sample window should not persist a 2nd snapshot
    await service.handle_orderbook_event(
        book.model_copy(update={"sequence": 2, "timestamp": dt.datetime.now(dt.UTC)})
    )
    async with session_factory() as session:
        result = await session.execute(select(OrderBookSnapshot))
        rows = result.scalars().all()
    assert len(rows) == 1
