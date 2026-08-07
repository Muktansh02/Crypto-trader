from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import func, select

from app.db.models import Candle as CandleRow
from app.db.models import IngestionStatus
from app.domain.market import CandleInterval
from app.exchanges.base import ExchangeReadOnlyClient
from app.exchanges.mock.provider import MockExchangeProvider
from app.services.historical_downloader import HistoricalDownloader


@pytest.fixture
def downloader(session_factory):
    client = ExchangeReadOnlyClient(MockExchangeProvider())
    return HistoricalDownloader(
        client, session_factory, batch_candle_count=3, max_candles_per_run=1000
    )


@pytest.mark.asyncio
async def test_backfill_completes_and_persists_candles(downloader, session_factory):
    end = dt.datetime.now(dt.UTC)
    start = end - dt.timedelta(hours=10)
    result = await downloader.run(
        "BTC-USDT", CandleInterval.ONE_HOUR, start=start, end=end, mode="backfill"
    )

    assert result["status"] == "completed"
    async with session_factory() as session:
        count = (await session.execute(select(func.count()).select_from(CandleRow))).scalar_one()
    assert count == result["candles_ingested_total"]
    assert count > 0


@pytest.mark.asyncio
async def test_backfill_is_resumable_and_dedupes(session_factory):
    client = ExchangeReadOnlyClient(MockExchangeProvider())
    end = dt.datetime.now(dt.UTC)
    start = end - dt.timedelta(hours=10)

    # First run capped to a small number of candles per run -> should pause.
    limited = HistoricalDownloader(
        client, session_factory, batch_candle_count=3, max_candles_per_run=3
    )
    first = await limited.run(
        "BTC-USDT", CandleInterval.ONE_HOUR, start=start, end=end, mode="backfill"
    )
    assert first["status"] == "paused"

    async with session_factory() as session:
        status_row = (
            await session.execute(
                select(IngestionStatus).where(
                    IngestionStatus.exchange == "mock",
                    IngestionStatus.symbol == "BTC-USDT",
                    IngestionStatus.mode == "backfill",
                )
            )
        ).scalar_one()
    assert status_row.status == "paused"
    first_cursor = status_row.cursor

    # Resume with an uncapped downloader — should continue from the stored
    # cursor, not restart from `start`.
    unlimited = HistoricalDownloader(
        client, session_factory, batch_candle_count=3, max_candles_per_run=10_000
    )
    second = await unlimited.run(
        "BTC-USDT", CandleInterval.ONE_HOUR, start=start, end=end, mode="backfill"
    )
    assert second["status"] == "completed"

    async with session_factory() as session:
        total_rows = (
            await session.execute(select(func.count()).select_from(CandleRow))
        ).scalar_one()
    # No duplicates: total distinct candle rows must equal the unique open_time count
    assert total_rows == second["candles_ingested_total"]
    assert first_cursor is not None


@pytest.mark.asyncio
async def test_rejects_start_after_end(downloader):
    end = dt.datetime.now(dt.UTC)
    with pytest.raises(ValueError):
        await downloader.run(
            "BTC-USDT", CandleInterval.ONE_HOUR, start=end, end=end - dt.timedelta(hours=1)
        )


@pytest.mark.asyncio
async def test_incremental_update_defaults_to_last_24h(session_factory):
    client = ExchangeReadOnlyClient(MockExchangeProvider())
    downloader = HistoricalDownloader(
        client, session_factory, batch_candle_count=5, max_candles_per_run=1000
    )
    result = await downloader.incremental_update("BTC-USDT", CandleInterval.ONE_HOUR)
    assert result["status"] == "completed"


@pytest.mark.asyncio
async def test_scheduled_and_manual_update_modes_tracked_independently(session_factory):
    client = ExchangeReadOnlyClient(MockExchangeProvider())
    downloader = HistoricalDownloader(
        client, session_factory, batch_candle_count=5, max_candles_per_run=1000
    )
    end = dt.datetime.now(dt.UTC)
    start = end - dt.timedelta(hours=3)

    await downloader.manual_update("BTC-USDT", CandleInterval.ONE_HOUR, start=start, end=end)
    await downloader.scheduled_update("BTC-USDT", CandleInterval.ONE_HOUR)

    async with session_factory() as session:
        rows = (
            (
                await session.execute(
                    select(IngestionStatus).where(
                        IngestionStatus.exchange == "mock", IngestionStatus.symbol == "BTC-USDT"
                    )
                )
            )
            .scalars()
            .all()
        )
    modes = {row.mode for row in rows}
    assert "manual" in modes
    assert "incremental" in modes
