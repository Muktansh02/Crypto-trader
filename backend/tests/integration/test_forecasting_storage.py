from __future__ import annotations

import datetime as dt

import pytest

from app.forecasting import storage
from app.forecasting.baselines import BaselineForecastModel
from app.forecasting.market_data_adapter import to_market_data_window
from app.forecasting.schema import ForecastHorizon, ForecastStatus
from tests.unit.test_forecasting_lookahead import _domain_candles


def _make_forecast():
    candles = _domain_candles(70)
    window = to_market_data_window(candles)
    model = BaselineForecastModel("naive")
    model.initialize()
    prepared = model.prepare_input(window)
    return model.forecast(prepared, market="BTC-USDT", horizon=ForecastHorizon.H1)


@pytest.mark.asyncio
async def test_save_and_retrieve_forecast_round_trip(session_factory):
    forecast = _make_forecast()
    async with session_factory() as session:
        await storage.save_forecast(session, forecast)
        await session.commit()

    async with session_factory() as session:
        rows = await storage.get_recent_forecasts(session, market="BTC-USDT", limit=10)
    assert len(rows) == 1
    assert rows[0].forecast_id == forecast.forecast_id
    assert rows[0].status == ForecastStatus.SUCCESS.value
    assert rows[0].model_id == "baseline-naive"
    assert len(rows[0].steps) == 12


@pytest.mark.asyncio
async def test_recent_forecasts_ordered_newest_first(session_factory):
    older = _make_forecast()
    newer = _make_forecast().model_copy(
        update={"generated_at": older.generated_at + dt.timedelta(minutes=5)}
    )
    async with session_factory() as session:
        await storage.save_forecast(session, older)
        await storage.save_forecast(session, newer)
        await session.commit()

    async with session_factory() as session:
        rows = await storage.get_recent_forecasts(session, market="BTC-USDT", limit=10)
    assert [r.forecast_id for r in rows] == [newer.forecast_id, older.forecast_id]


@pytest.mark.asyncio
async def test_recent_forecasts_scoped_to_market(session_factory):
    forecast = _make_forecast()
    async with session_factory() as session:
        await storage.save_forecast(session, forecast)
        await session.commit()

    async with session_factory() as session:
        rows = await storage.get_recent_forecasts(session, market="ETH-USDT", limit=10)
    assert rows == []


@pytest.mark.asyncio
async def test_record_and_get_evaluation(session_factory):
    forecast = _make_forecast()
    async with session_factory() as session:
        await storage.save_forecast(session, forecast)
        await storage.record_evaluation(
            session,
            forecast_id=forecast.forecast_id,
            target_time=forecast.steps[0].target_time,
            predicted_value=forecast.steps[0].predicted_value,
            actual_value=forecast.steps[0].predicted_value + 10.0,
            direction_correct=True,
            within_prediction_interval=None,
        )
        await session.commit()

    async with session_factory() as session:
        evaluations = await storage.get_evaluations(session, forecast_ids=[forecast.forecast_id])
    assert len(evaluations) == 1
    assert evaluations[0].absolute_error == pytest.approx(10.0)
    assert evaluations[0].direction_correct is True


@pytest.mark.asyncio
async def test_get_pending_evaluations_only_returns_fully_resolved_forecasts(session_factory):
    forecast = _make_forecast()
    async with session_factory() as session:
        await storage.save_forecast(session, forecast)
        await session.commit()

    last_target_time = dt.datetime.fromisoformat(forecast.steps[-1].target_time.isoformat())

    async with session_factory() as session:
        not_yet_due = await storage.get_pending_evaluations(
            session, market="BTC-USDT", as_of=last_target_time - dt.timedelta(hours=1)
        )
        due = await storage.get_pending_evaluations(
            session, market="BTC-USDT", as_of=last_target_time
        )
    assert not_yet_due == []
    assert len(due) == 1
    assert due[0].forecast_id == forecast.forecast_id
