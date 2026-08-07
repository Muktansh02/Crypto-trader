"""Persistence for canonical market-data models. Dedup/upsert semantics live
here so `market_data_service.py` and `historical_downloader.py` never issue
raw SQL themselves (CLAUDE.md: repositories hide SQLAlchemy).
"""

from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Candle as CandleRow
from app.db.models import (
    ConnectionEvent,
    DataValidationFailure,
    IngestionStatus,
    MarketRecord,
    OrderBookSnapshot,
    TickerSnapshot,
)
from app.db.models import MarketTrade as MarketTradeRow
from app.domain.market import Candle, CandleInterval, Market, OrderBook, Ticker, Trade


def _insert_on_conflict_do_nothing(
    session: AsyncSession, table, rows: list[dict], index_elements: list[str]
):
    dialect = session.bind.dialect.name if session.bind is not None else "postgresql"
    if dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert

        return (
            sqlite_insert(table).values(rows).on_conflict_do_nothing(index_elements=index_elements)
        )
    else:
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        return pg_insert(table).values(rows).on_conflict_do_nothing(index_elements=index_elements)


async def upsert_market(session: AsyncSession, market: Market) -> None:
    result = await session.execute(
        select(MarketRecord).where(
            MarketRecord.exchange == market.exchange, MarketRecord.symbol == market.symbol
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        session.add(
            MarketRecord(
                id=uuid.uuid4(),
                exchange=market.exchange,
                symbol=market.symbol,
                exchange_symbol=market.exchange_symbol,
                base_currency=market.base_currency,
                target_currency=market.target_currency,
                min_quantity=market.min_quantity,
                max_quantity=market.max_quantity,
                min_notional=market.min_notional,
                price_precision=market.price_precision,
                quantity_precision=market.quantity_precision,
                step_size=market.step_size,
                order_types=market.order_types,
                status=market.status.value,
                extra=market.extra,
            )
        )
    else:
        row.exchange_symbol = market.exchange_symbol
        row.base_currency = market.base_currency
        row.target_currency = market.target_currency
        row.min_quantity = market.min_quantity
        row.max_quantity = market.max_quantity
        row.min_notional = market.min_notional
        row.price_precision = market.price_precision
        row.quantity_precision = market.quantity_precision
        row.step_size = market.step_size
        row.order_types = market.order_types
        row.status = market.status.value
        row.extra = market.extra


async def insert_candles(session: AsyncSession, candles: list[Candle]) -> int:
    if not candles:
        return 0
    rows = [
        {
            "time": c.open_time,
            "exchange": c.exchange,
            "symbol": c.symbol,
            "interval": c.interval.value,
            "open": c.open,
            "high": c.high,
            "low": c.low,
            "close": c.close,
            "volume": c.volume,
        }
        for c in candles
    ]
    stmt = _insert_on_conflict_do_nothing(
        session,
        CandleRow.__table__,
        rows,
        index_elements=["time", "exchange", "symbol", "interval"],
    )
    result = await session.execute(stmt)
    return result.rowcount or 0


async def get_candles(
    session: AsyncSession,
    *,
    exchange: str,
    symbol: str,
    interval: str,
    start: dt.datetime,
    end: dt.datetime,
) -> list[Candle]:
    """Read path for stored OHLCV — used by `app/backtesting/` to source
    historical data for replay/backtesting. Returns canonical `Candle`
    domain models, ascending by `open_time` (DATABASE.md §4)."""
    result = await session.execute(
        select(CandleRow)
        .where(
            CandleRow.exchange == exchange,
            CandleRow.symbol == symbol,
            CandleRow.interval == interval,
            CandleRow.time >= start,
            CandleRow.time < end,
        )
        .order_by(CandleRow.time)
    )
    rows = result.scalars().all()
    return [
        Candle(
            exchange=row.exchange,
            symbol=row.symbol,
            interval=CandleInterval(row.interval),
            open_time=row.time,
            open=row.open,
            high=row.high,
            low=row.low,
            close=row.close,
            volume=row.volume,
        )
        for row in rows
    ]


async def insert_ticker_snapshot(session: AsyncSession, ticker: Ticker) -> None:
    stmt = _insert_on_conflict_do_nothing(
        session,
        TickerSnapshot.__table__,
        [
            {
                "time": ticker.timestamp,
                "exchange": ticker.exchange,
                "symbol": ticker.symbol,
                "last_price": ticker.last_price,
                "bid": ticker.bid,
                "ask": ticker.ask,
                "volume_24h": ticker.volume_24h,
            }
        ],
        index_elements=["time", "exchange", "symbol"],
    )
    await session.execute(stmt)


async def insert_market_trades(session: AsyncSession, trades: list[Trade]) -> int:
    if not trades:
        return 0
    rows = [
        {
            "id": uuid.uuid4(),
            "time": t.timestamp,
            "exchange": t.exchange,
            "symbol": t.symbol,
            "trade_id": t.trade_id,
            "price": t.price,
            "quantity": t.quantity,
            "side": t.side.value,
        }
        for t in trades
    ]
    stmt = _insert_on_conflict_do_nothing(
        session, MarketTradeRow.__table__, rows, index_elements=["exchange", "symbol", "trade_id"]
    )
    result = await session.execute(stmt)
    return result.rowcount or 0


async def insert_order_book_snapshot(session: AsyncSession, book: OrderBook) -> None:
    session.add(
        OrderBookSnapshot(
            id=uuid.uuid4(),
            time=book.timestamp,
            exchange=book.exchange,
            symbol=book.symbol,
            bids=[{"price": str(lvl.price), "quantity": str(lvl.quantity)} for lvl in book.bids],
            asks=[{"price": str(lvl.price), "quantity": str(lvl.quantity)} for lvl in book.asks],
            sequence=book.sequence,
        )
    )


async def record_connection_event(
    session: AsyncSession, exchange: str, event_type: str, detail: str | None = None
) -> None:
    session.add(
        ConnectionEvent(
            id=uuid.uuid4(),
            time=dt.datetime.now(dt.UTC),
            exchange=exchange,
            event_type=event_type,
            detail=detail,
        )
    )


async def record_data_validation_failure(
    session: AsyncSession,
    *,
    exchange: str,
    symbol: str | None,
    source: str,
    reason: str,
    raw_payload: dict | None = None,
) -> None:
    session.add(
        DataValidationFailure(
            id=uuid.uuid4(),
            time=dt.datetime.now(dt.UTC),
            exchange=exchange,
            symbol=symbol,
            source=source,
            reason=reason,
            raw_payload=raw_payload,
        )
    )


async def get_ingestion_status(
    session: AsyncSession, *, exchange: str, symbol: str, interval: str, mode: str
) -> IngestionStatus | None:
    result = await session.execute(
        select(IngestionStatus).where(
            IngestionStatus.exchange == exchange,
            IngestionStatus.symbol == symbol,
            IngestionStatus.interval == interval,
            IngestionStatus.mode == mode,
        )
    )
    return result.scalar_one_or_none()


async def upsert_ingestion_status(
    session: AsyncSession,
    *,
    exchange: str,
    symbol: str,
    interval: str,
    mode: str,
    **fields,
) -> IngestionStatus:
    row = await get_ingestion_status(
        session, exchange=exchange, symbol=symbol, interval=interval, mode=mode
    )
    if row is None:
        row = IngestionStatus(
            id=uuid.uuid4(),
            exchange=exchange,
            symbol=symbol,
            interval=interval,
            mode=mode,
            **fields,
        )
        session.add(row)
    else:
        for key, value in fields.items():
            setattr(row, key, value)
    return row
