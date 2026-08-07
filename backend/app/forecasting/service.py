"""Forecasting orchestration service — the one place that wires together
market data sourcing, the input pipeline, the model registry, the
inference cache, health tracking, and storage. The API layer
(`app/api/v1/forecasting_routes.py`) depends only on this, never directly
on `registry.py`/`chronos_model.py`.

No exchange/execution import here either — historical candles are read
from the DB (already-ingested data, via `app.db.repository.get_candles`),
never fetched live from CoinDCX mid-forecast. See `security_guard.py`.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import repository as market_repo
from app.domain.market import CandleInterval
from app.forecasting import storage
from app.forecasting.cache import CacheKey, InferenceCache
from app.forecasting.health import ModelHealthTracker, get_default_tracker
from app.forecasting.interface import ForecastValidationError
from app.forecasting.market_data_adapter import to_market_data_window
from app.forecasting.registry import ForecastModelRegistry, get_default_registry
from app.forecasting.schema import (
    Forecast,
    ForecastHorizon,
    ForecastMetadata,
    ForecastStatus,
)


class InsufficientHistoryError(Exception):
    pass


class ModelUnavailableError(Exception):
    """The requested model_id is registered but failed to initialize (e.g.
    chronos-forecasting/torch not installed, or — as in this session's own
    development sandbox — the model weights can't be downloaded because
    huggingface.co is blocked by network policy; see
    docs/model-selection.md §9). Distinguished from `UnknownModelError`
    (registry.py): that's "no such model_id", this is "the model_id exists
    but couldn't load"."""


class ForecastingService:
    def __init__(
        self,
        *,
        registry: ForecastModelRegistry | None = None,
        cache: InferenceCache | None = None,
        health_tracker: ModelHealthTracker | None = None,
    ) -> None:
        self._registry = registry or get_default_registry()
        self._cache = cache or InferenceCache()
        self._health = health_tracker or get_default_tracker()

    async def generate_forecast(
        self,
        session: AsyncSession,
        *,
        market: str,
        exchange: str,
        interval: CandleInterval,
        horizon: ForecastHorizon,
        model_id: str | None = None,
        context_candles: int = 256,
        as_of: dt.datetime | None = None,
        persist: bool = True,
    ) -> Forecast:
        try:
            model = self._registry.get(model_id)
        except RuntimeError as exc:
            raise ModelUnavailableError(str(exc)) from exc
        resolved_model_id = model.metadata().model_id

        end = as_of or dt.datetime.now(dt.UTC)
        # Generous lookback window in wall-clock time; get_candles itself
        # bounds the result to what's actually stored — this only needs to
        # comfortably cover `context_candles` bars at the given interval.
        from app.domain.market import interval_to_timedelta

        lookback = interval_to_timedelta(interval) * (context_candles * 3)
        start = end - lookback

        candles = await market_repo.get_candles(
            session, exchange=exchange, symbol=market, interval=interval.value, start=start, end=end
        )
        if not candles:
            raise InsufficientHistoryError(
                f"no stored candles for {exchange}/{market}/{interval.value}"
            )
        candles = candles[-context_candles:]

        window = to_market_data_window(candles, as_of=as_of)

        cache_key = CacheKey(
            market=market,
            input_data_timestamp=window.as_of,
            horizon=horizon,
            model_id=resolved_model_id,
            model_version=model.metadata().model_version,
            feature_version="v1",
        )
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        try:
            model.validate_input(window, horizon)
        except ForecastValidationError as exc:
            self._health.record_data_validation_failure(resolved_model_id)
            forecast = _rejected_forecast(market, horizon, model.metadata(), str(exc))
            if persist:
                await self._persist(session, forecast)
            return forecast

        prepared = model.prepare_input(window)
        try:
            forecast = model.forecast(prepared, market=market, horizon=horizon)
        except Exception as exc:  # noqa: BLE001 - convert to a reported ERROR forecast, not a crash
            self._health.record_forecast_failure(resolved_model_id, str(exc))
            forecast = Forecast(
                market=market,
                horizon=horizon,
                status=ForecastStatus.ERROR,
                model=model.metadata(),
                warnings=(str(exc),),
            )
            if persist:
                await self._persist(session, forecast)
            return forecast

        self._health.record_forecast_success(
            resolved_model_id, forecast.inference_latency_ms or 0.0, forecast.generated_at
        )
        self._cache.put(cache_key, forecast)
        if persist:
            await self._persist(session, forecast)
        return forecast

    @staticmethod
    async def _persist(session: AsyncSession, forecast: Forecast) -> None:
        await storage.save_forecast(session, forecast)
        await session.commit()

    def health_snapshot(self) -> dict[str, dict[str, object]]:
        return self._registry.health_snapshot()

    def available_models(self) -> list[str]:
        return self._registry.available_model_ids()


def _rejected_forecast(
    market: str, horizon: ForecastHorizon, model: ForecastMetadata, reason: str
) -> Forecast:
    status = (
        ForecastStatus.REJECTED_UNSUPPORTED_HORIZON
        if "UNSUPPORTED_HORIZON" in reason
        else ForecastStatus.REJECTED_DATA_QUALITY
    )
    return Forecast(market=market, horizon=horizon, status=status, model=model, warnings=(reason,))
