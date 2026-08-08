"""Forecasting API (repo ROADMAP.md Phase 8 / external task spec "Phase 7").

Read-mostly and computational — behind auth like the rest of the app's
non-health routes, but nothing here can place an order, touch a balance,
or read exchange credentials (`app/forecasting/security_guard.py`).
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.db.models import User
from app.domain.market import CandleInterval
from app.forecasting.schema import Forecast, ForecastHorizon
from app.forecasting.service import (
    ForecastingService,
    InsufficientHistoryError,
    ModelUnavailableError,
)
from app.forecasting.storage import get_recent_forecasts

router = APIRouter(prefix="/forecasting", tags=["forecasting"])


def _service(request: Request) -> ForecastingService:
    return request.app.state.forecasting_service


class GenerateForecastRequest(BaseModel):
    market: str
    exchange: str = "coindcx"
    interval: CandleInterval = CandleInterval.ONE_HOUR
    horizon: ForecastHorizon = ForecastHorizon.H1
    model_id: str | None = None
    context_candles: int = 256
    # Optional: pin the reference "now" for the forecast, e.g. to request a
    # forecast as of a specific historical instant using already-stored
    # candles (backtesting/replay-style use). Defaults to wall-clock now.
    as_of: datetime | None = None


@router.get("/models")
async def list_models(
    _user: User = Depends(get_current_user),
    service: ForecastingService = Depends(_service),
) -> dict:
    return {
        "available_model_ids": service.available_models(),
        "health": service.health_snapshot(),
    }


@router.post("/forecast", response_model=Forecast)
async def generate_forecast(
    payload: GenerateForecastRequest,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    service: ForecastingService = Depends(_service),
) -> Forecast:
    try:
        return await service.generate_forecast(
            db,
            market=payload.market,
            exchange=payload.exchange,
            interval=payload.interval,
            horizon=payload.horizon,
            model_id=payload.model_id,
            context_candles=payload.context_candles,
            as_of=payload.as_of,
        )
    except InsufficientHistoryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ModelUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/forecasts/{market}")
async def recent_forecasts(
    market: str,
    limit: int = 50,
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = await get_recent_forecasts(db, market=market, limit=limit)
    return [
        {
            "forecast_id": row.forecast_id,
            "market": row.market,
            "generated_at": row.generated_at.isoformat(),
            "horizon": row.horizon,
            "status": row.status,
            "model_id": row.model_id,
            "model_version": row.model_version,
            "last_observed_value": row.last_observed_value,
            "expected_return_pct": row.expected_return_pct,
            "direction": row.direction,
            "uncertainty_score": row.uncertainty_score,
            "inference_latency_ms": row.inference_latency_ms,
            "steps": row.steps,
            "warnings": row.warnings,
        }
        for row in rows
    ]


@router.get("/health")
async def forecasting_health(
    _user: User = Depends(get_current_user),
    service: ForecastingService = Depends(_service),
) -> dict:
    return service.health_snapshot()
