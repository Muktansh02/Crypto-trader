"""Persistence for `Forecast`/evaluation records. Hides SQLAlchemy from the
rest of `app.forecasting`, matching `app/db/repository.py`'s convention.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ForecastEvaluation, ForecastRecord
from app.forecasting.schema import Forecast


async def save_forecast(session: AsyncSession, forecast: Forecast) -> ForecastRecord:
    row = ForecastRecord(
        forecast_id=forecast.forecast_id,
        market=forecast.market,
        generated_at=forecast.generated_at,
        horizon=forecast.horizon.value,
        status=forecast.status.value,
        model_id=forecast.model.model_id,
        model_version=forecast.model.model_version,
        model_library_version=forecast.model.model_library_version,
        feature_version=forecast.feature_version,
        input_data_timestamp=forecast.input_data_timestamp,
        inference_latency_ms=forecast.inference_latency_ms,
        last_observed_value=forecast.last_observed_value,
        expected_return_pct=forecast.expected_return_pct,
        direction=forecast.direction.value if forecast.direction else None,
        uncertainty_score=forecast.uncertainty_score,
        steps=[
            {
                "step_index": s.step_index,
                "target_time": s.target_time.isoformat(),
                "predicted_value": s.predicted_value,
                "interval": (
                    {
                        "quantile_low": s.interval.quantile_low,
                        "quantile_high": s.interval.quantile_high,
                        "lower": s.interval.lower,
                        "upper": s.interval.upper,
                        "is_model_native": s.interval.is_model_native,
                    }
                    if s.interval
                    else None
                ),
            }
            for s in forecast.steps
        ],
        warnings=list(forecast.warnings),
    )
    session.add(row)
    await session.flush()
    return row


async def get_recent_forecasts(
    session: AsyncSession, *, market: str, limit: int = 50
) -> list[ForecastRecord]:
    result = await session.execute(
        select(ForecastRecord)
        .where(ForecastRecord.market == market)
        .order_by(ForecastRecord.generated_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def get_pending_evaluations(
    session: AsyncSession, *, market: str, as_of: dt.datetime
) -> list[ForecastRecord]:
    """Forecasts whose steps have fully resolved (last target_time <=
    `as_of`) but have no `ForecastEvaluation` rows yet — candidates for
    `record_evaluation` once actual prices are known."""
    result = await session.execute(
        select(ForecastRecord).where(
            ForecastRecord.market == market,
            ForecastRecord.status == "success",
        )
    )
    rows = result.scalars().all()
    pending = []
    for row in rows:
        if not row.steps:
            continue
        last_target = dt.datetime.fromisoformat(row.steps[-1]["target_time"])
        if last_target <= as_of:
            pending.append(row)
    return pending


async def record_evaluation(
    session: AsyncSession,
    *,
    forecast_id: str,
    target_time: dt.datetime,
    predicted_value: float,
    actual_value: float,
    direction_correct: bool | None,
    within_prediction_interval: bool | None,
) -> ForecastEvaluation:
    row = ForecastEvaluation(
        forecast_id=forecast_id,
        target_time=target_time,
        predicted_value=predicted_value,
        actual_value=actual_value,
        absolute_error=abs(actual_value - predicted_value),
        direction_correct=direction_correct,
        within_prediction_interval=within_prediction_interval,
    )
    session.add(row)
    await session.flush()
    return row


async def get_evaluations(
    session: AsyncSession, *, forecast_ids: list[str]
) -> list[ForecastEvaluation]:
    if not forecast_ids:
        return []
    result = await session.execute(
        select(ForecastEvaluation).where(ForecastEvaluation.forecast_id.in_(forecast_ids))
    )
    return list(result.scalars().all())
