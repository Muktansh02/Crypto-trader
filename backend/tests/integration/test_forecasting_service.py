from __future__ import annotations

import datetime as dt
from decimal import Decimal

import pytest

from app.db.models import Candle as CandleRow
from app.forecasting.baselines import BaselineForecastModel
from app.forecasting.registry import ForecastModelRegistry
from app.forecasting.schema import ForecastHorizon, ForecastStatus
from app.forecasting.service import (
    ForecastingService,
    InsufficientHistoryError,
    ModelUnavailableError,
)


async def _seed_candles(session_factory, *, symbol="BTC-USDT", count=100):
    start = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    async with session_factory() as session:
        for i in range(count):
            price = 50_000 + (i % 10)
            session.add(
                CandleRow(
                    time=start + dt.timedelta(hours=i),
                    exchange="mock",
                    symbol=symbol,
                    interval="1h",
                    open=Decimal(price),
                    high=Decimal(price + 3),
                    low=Decimal(price - 3),
                    close=Decimal(price + 1),
                    volume=Decimal(1000),
                )
            )
        await session.commit()
    return start, start + dt.timedelta(hours=count)


def _baseline_only_registry() -> ForecastModelRegistry:
    registry = ForecastModelRegistry()
    registry.register("baseline-naive", lambda: BaselineForecastModel("naive"), is_default=True)
    registry.register("baseline-drift", lambda: BaselineForecastModel("drift"))
    return registry


@pytest.mark.asyncio
async def test_generate_forecast_success_against_seeded_candles(session_factory):
    _, end = await _seed_candles(session_factory)
    service = ForecastingService(registry=_baseline_only_registry())

    async with session_factory() as session:
        from app.domain.market import CandleInterval

        forecast = await service.generate_forecast(
            session,
            market="BTC-USDT",
            exchange="mock",
            interval=CandleInterval.ONE_HOUR,
            horizon=ForecastHorizon.H1,
            as_of=end - dt.timedelta(hours=1),
        )
        await session.commit()

    assert forecast.status == ForecastStatus.SUCCESS
    assert forecast.model.model_id == "baseline-naive"


@pytest.mark.asyncio
async def test_generate_forecast_raises_on_no_stored_candles(session_factory):
    service = ForecastingService(registry=_baseline_only_registry())
    async with session_factory() as session:
        from app.domain.market import CandleInterval

        with pytest.raises(InsufficientHistoryError):
            await service.generate_forecast(
                session,
                market="DOES-NOT-EXIST",
                exchange="mock",
                interval=CandleInterval.ONE_HOUR,
                horizon=ForecastHorizon.H1,
            )


@pytest.mark.asyncio
async def test_generate_forecast_caches_identical_requests(session_factory):
    _, end = await _seed_candles(session_factory)
    service = ForecastingService(registry=_baseline_only_registry())
    as_of = end - dt.timedelta(hours=1)

    async with session_factory() as session:
        from app.domain.market import CandleInterval

        first = await service.generate_forecast(
            session,
            market="BTC-USDT",
            exchange="mock",
            interval=CandleInterval.ONE_HOUR,
            horizon=ForecastHorizon.H1,
            as_of=as_of,
        )
        second = await service.generate_forecast(
            session,
            market="BTC-USDT",
            exchange="mock",
            interval=CandleInterval.ONE_HOUR,
            horizon=ForecastHorizon.H1,
            as_of=as_of,
        )
        await session.commit()

    assert first.forecast_id == second.forecast_id  # served from cache, not recomputed


@pytest.mark.asyncio
async def test_generate_forecast_raises_model_unavailable_for_unloadable_model(session_factory):
    _, end = await _seed_candles(session_factory)

    def _broken_factory():
        class _Broken(BaselineForecastModel):
            def initialize(self):
                raise RuntimeError("simulated: model failed to load")

        return _Broken("naive")

    registry = ForecastModelRegistry()
    registry.register("broken-model", _broken_factory)
    service = ForecastingService(registry=registry)

    async with session_factory() as session:
        from app.domain.market import CandleInterval

        with pytest.raises(ModelUnavailableError):
            await service.generate_forecast(
                session,
                market="BTC-USDT",
                exchange="mock",
                interval=CandleInterval.ONE_HOUR,
                horizon=ForecastHorizon.H1,
                model_id="broken-model",
                as_of=end - dt.timedelta(hours=1),
            )


@pytest.mark.asyncio
async def test_generate_forecast_raises_model_unavailable_when_load_hangs(
    session_factory, monkeypatch
):
    """A model whose `initialize()` never returns (e.g. a network-blocked
    Hugging Face Hub download that ignores its own timeout) must not hang
    the API request forever — ForecastingService bounds every blocking
    model call with `_MODEL_CALL_TIMEOUT_SECONDS`."""
    import time

    from app.forecasting import service as service_module

    monkeypatch.setattr(service_module, "_MODEL_CALL_TIMEOUT_SECONDS", 0.05)
    _, end = await _seed_candles(session_factory)

    def _hanging_factory():
        class _Hangs(BaselineForecastModel):
            def initialize(self):
                time.sleep(5)

        return _Hangs("naive")

    registry = ForecastModelRegistry()
    registry.register("hangs-model", _hanging_factory)
    service = ForecastingService(registry=registry)

    async with session_factory() as session:
        from app.domain.market import CandleInterval

        with pytest.raises(ModelUnavailableError, match="timed out"):
            await service.generate_forecast(
                session,
                market="BTC-USDT",
                exchange="mock",
                interval=CandleInterval.ONE_HOUR,
                horizon=ForecastHorizon.H1,
                model_id="hangs-model",
                as_of=end - dt.timedelta(hours=1),
            )


@pytest.mark.asyncio
async def test_generate_forecast_rejected_data_quality_still_persisted(session_factory):
    # "drift" needs >= 2 candles (BaselineForecastModel.validate_input);
    # seeding exactly 1 guarantees INSUFFICIENT_HISTORY rather than success.
    _, end = await _seed_candles(session_factory, count=1)
    service = ForecastingService(registry=_baseline_only_registry())

    async with session_factory() as session:
        from app.domain.market import CandleInterval

        forecast = await service.generate_forecast(
            session,
            market="BTC-USDT",
            exchange="mock",
            interval=CandleInterval.ONE_HOUR,
            horizon=ForecastHorizon.H1,
            model_id="baseline-drift",
            context_candles=256,
            as_of=end,
        )
        await session.commit()

    assert forecast.status != ForecastStatus.SUCCESS
    assert forecast.warnings
