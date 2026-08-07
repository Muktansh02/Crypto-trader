"""Historical candle downloader (task spec §"Historical Data").

Configurable ingestion supporting backfill / incremental update / scheduled
update / manual update, all represented as an `IngestionStatus` row keyed by
(exchange, symbol, interval, mode) so each mode's progress is tracked and
resumable independently. Downloads in bounded batches, respects a
per-run candle cap (`max_candles_per_run` — "do not blindly download
unlimited historical data"), retries transient failures, and relies on
`insert_candles`'s unique-constraint upsert for duplicate avoidance.
"""

from __future__ import annotations

import asyncio
import datetime as dt

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.logging import get_logger
from app.db import repository as repo
from app.domain.errors import ExchangeError, NetworkError, RateLimitError
from app.domain.errors import TimeoutError as ExchangeTimeoutError
from app.domain.market import CandleInterval, interval_to_timedelta
from app.exchanges.base import ExchangeReadOnlyClient
from app.services.market_data_service import MarketDataService

logger = get_logger(__name__)

TRANSIENT_ERRORS = (NetworkError, ExchangeTimeoutError, RateLimitError)


class HistoricalDownloader:
    def __init__(
        self,
        exchange_client: ExchangeReadOnlyClient,
        session_factory: async_sessionmaker,
        *,
        market_data_service: MarketDataService | None = None,
        batch_candle_count: int = 500,
        max_candles_per_run: int = 50_000,
        max_retries_per_batch: int = 3,
    ):
        self.exchange_client = exchange_client
        self.session_factory = session_factory
        self.market_data_service = market_data_service
        self.batch_candle_count = batch_candle_count
        self.max_candles_per_run = max_candles_per_run
        self.max_retries_per_batch = max_retries_per_batch

    async def run(
        self,
        symbol: str,
        interval: CandleInterval,
        *,
        start: dt.datetime,
        end: dt.datetime,
        mode: str = "backfill",
    ) -> dict:
        """Run one ingestion pass. Safe to call repeatedly — resumes from the
        stored cursor if a previous run for this (symbol, interval, mode) was
        interrupted or hit the per-run cap."""
        if start >= end:
            raise ValueError("start must be before end")
        exchange = self.exchange_client.exchange_name
        step = interval_to_timedelta(interval)
        batch_span = step * self.batch_candle_count

        async with self.session_factory() as session:
            status_row = await repo.upsert_ingestion_status(
                session,
                exchange=exchange,
                symbol=symbol,
                interval=interval.value,
                mode=mode,
                status="running",
                range_start=start,
                range_end=end,
                cursor=None,
                candles_ingested=0,
                last_error=None,
            )
            cursor = status_row.cursor or status_row.range_start or start
            already_ingested = status_row.candles_ingested or 0
            await session.commit()

        total_ingested = already_ingested
        run_ingested = 0

        while cursor < end and run_ingested < self.max_candles_per_run:
            batch_end = min(end, cursor + batch_span)
            candles = await self._fetch_with_retry(symbol, interval, cursor, batch_end)

            if candles:
                async with self.session_factory() as session:
                    # NOTE: intentionally count fetched candles, not the
                    # dedup-insert's `rowcount` — rowcount for a bulk
                    # ON CONFLICT DO NOTHING insert is not reliably portable
                    # across dialects (notably sqlite), so it's unsuitable as
                    # a progress counter. Persistence itself still dedupes
                    # correctly via the unique constraint regardless.
                    await repo.insert_candles(session, candles)
                    total_ingested += len(candles)
                    run_ingested += len(candles)
                    last_open_time = max(c.open_time for c in candles)
                    new_cursor = last_open_time + step
                    await repo.upsert_ingestion_status(
                        session,
                        exchange=exchange,
                        symbol=symbol,
                        interval=interval.value,
                        mode=mode,
                        cursor=new_cursor,
                        candles_ingested=total_ingested,
                        status="running",
                    )
                    await session.commit()
                cursor = new_cursor
            else:
                # no data for this window — advance past it rather than looping forever
                cursor = batch_end

        final_status = "completed" if cursor >= end else "paused"
        async with self.session_factory() as session:
            await repo.upsert_ingestion_status(
                session,
                exchange=exchange,
                symbol=symbol,
                interval=interval.value,
                mode=mode,
                status=final_status,
                cursor=cursor,
                candles_ingested=total_ingested,
            )
            await session.commit()

        logger.info(
            "historical_backfill_run_complete",
            exchange=exchange,
            symbol=symbol,
            interval=interval.value,
            mode=mode,
            status=final_status,
            candles_ingested_this_run=run_ingested,
            candles_ingested_total=total_ingested,
        )
        return {
            "status": final_status,
            "cursor": cursor,
            "candles_ingested_this_run": run_ingested,
            "candles_ingested_total": total_ingested,
        }

    async def incremental_update(self, symbol: str, interval: CandleInterval) -> dict:
        """Continue from wherever the `incremental` ingestion status left off
        (or the last 24h if never run) up to now."""
        exchange = self.exchange_client.exchange_name
        now = dt.datetime.now(dt.UTC)
        async with self.session_factory() as session:
            status_row = await repo.get_ingestion_status(
                session,
                exchange=exchange,
                symbol=symbol,
                interval=interval.value,
                mode="incremental",
            )
        start = (
            status_row.cursor if status_row and status_row.cursor else now - dt.timedelta(days=1)
        )
        return await self.run(symbol, interval, start=start, end=now, mode="incremental")

    async def scheduled_update(self, symbol: str, interval: CandleInterval) -> dict:
        return await self.incremental_update(symbol, interval)

    async def manual_update(
        self, symbol: str, interval: CandleInterval, *, start: dt.datetime, end: dt.datetime
    ) -> dict:
        return await self.run(symbol, interval, start=start, end=end, mode="manual")

    async def _fetch_with_retry(
        self, symbol: str, interval: CandleInterval, start: dt.datetime, end: dt.datetime
    ):
        attempt = 0
        while True:
            attempt += 1
            try:
                return await self.exchange_client.get_candles(symbol, interval, start, end)
            except TRANSIENT_ERRORS as exc:
                if attempt > self.max_retries_per_batch:
                    logger.error(
                        "historical_backfill_batch_failed",
                        symbol=symbol,
                        interval=interval.value,
                        start=start.isoformat(),
                        end=end.isoformat(),
                        error=str(exc),
                    )
                    if self.market_data_service is not None:
                        await self.market_data_service.record_validation_failure(
                            symbol=symbol, source="historical_backfill", reason=str(exc)
                        )
                    return []
                await asyncio.sleep(min(8.0, 0.5 * (2 ** (attempt - 1))))
            except ExchangeError as exc:
                logger.error(
                    "historical_backfill_non_retryable_error", symbol=symbol, error=str(exc)
                )
                return []
