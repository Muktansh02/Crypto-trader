"""Strategy & Signal Intelligence Engine API router: strategies, signals,
regimes, backtests.

No auth, no persistence — see `schemas.py` module docstring and
API_REFERENCE.md for the documented scope limitation. Endpoints operate
in-memory on the request body's candles. Mounted under the main
`api_router` (see `app/api/v1/router.py`), which already carries the
`/api/v1` prefix — this router must not add its own.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.domain.position import flat_position
from app.strategies.backtest import (
    BacktestConfig,
    TransactionCostConfig,
    cash_benchmark_return_pct,
    run_backtest,
)
from app.strategies.base import IStrategy, StrategyConfig, StrategyContext, build_config
from app.strategies.features.pipeline import compute_features, validate_market_data
from app.strategies.market_types import Candle, MarketDataWindow, Timeframe
from app.strategies.regime import detect_regime
from app.strategies.registry import default_registry

from . import schemas

router = APIRouter(tags=["strategy-engine"])


def _to_candles(
    market: str, timeframe: Timeframe, candles_in: list[schemas.CandleIn]
) -> list[Candle]:
    return [
        Candle(
            market=market,
            timeframe=timeframe,
            open_time=c.open_time,
            close_time=c.close_time,
            open=c.open,
            high=c.high,
            low=c.low,
            close=c.close,
            volume=c.volume,
        )
        for c in candles_in
    ]


@router.get("/strategies", response_model=list[schemas.StrategySummaryOut])
def list_strategies() -> list[schemas.StrategySummaryOut]:
    registry = default_registry()
    out = []
    for strategy_id in registry.all_ids():
        cls = registry.get(strategy_id)
        out.append(_summarize(strategy_id, cls, registry.is_enabled(strategy_id)))
    return out


@router.get("/strategies/{strategy_id}", response_model=schemas.StrategySummaryOut)
def get_strategy(strategy_id: str) -> schemas.StrategySummaryOut:
    registry = default_registry()
    try:
        cls = registry.get(strategy_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _summarize(strategy_id, cls, registry.is_enabled(strategy_id))


def _summarize(strategy_id: str, cls: type[IStrategy], enabled: bool) -> schemas.StrategySummaryOut:
    return schemas.StrategySummaryOut(
        strategy_id=strategy_id,
        strategy_version=cls(_probe_config(cls)).strategy_version,
        enabled=enabled,
        required_timeframes=[tf.value for tf in cls.required_timeframes],
        preferred_regimes=[r.value for r in cls.preferred_regimes],
        min_history_candles=cls.min_history_candles,
        parameters=[
            schemas.StrategyParameterOut(
                name=p.name,
                type=p.type.value,
                default=p.default,
                description=p.description,
                minimum=p.minimum,
                maximum=p.maximum,
            )
            for p in cls.parameter_specs()
        ],
    )


def _probe_config(cls: type[IStrategy]) -> StrategyConfig:
    return build_config(cls.parameter_specs(), strategy_id=cls.STRATEGY_ID, strategy_version="v1")


@router.post("/signals/generate", response_model=schemas.SignalOut)
def generate_signal(strategy_id: str, request: schemas.GenerateSignalRequest) -> schemas.SignalOut:
    registry = default_registry()
    try:
        cls = registry.get(strategy_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    config = build_config(
        cls.parameter_specs(),
        strategy_id=strategy_id,
        strategy_version="v1",
        overrides=request.parameter_overrides,
    )
    strategy = cls(config)
    strategy.initialize()

    candles = _to_candles(request.market, request.timeframe, request.candles)
    if not candles:
        raise HTTPException(status_code=400, detail="candles must not be empty")
    window = MarketDataWindow(
        market=request.market,
        timeframe=request.timeframe,
        as_of=candles[-1].close_time,
        candles=tuple(candles),
    )
    features = strategy.calculate_features(window)
    context = StrategyContext(
        as_of=window.as_of,
        primary_market=request.market,
        windows={request.timeframe: window},
        position=flat_position(request.market),
        config=config,
    )
    signal = strategy.generate_signal(context, features)
    return schemas.SignalOut(
        timestamp=signal.timestamp,
        market=signal.market,
        strategy_id=signal.strategy_id,
        strategy_version=signal.strategy_version,
        action=signal.action,
        strength=signal.strength.strength,
        confidence=signal.strength.model_confidence,
        regime=signal.regime,
        reason=signal.reason,
        stop_loss=signal.stop_loss,
        take_profit=signal.take_profit,
    )


@router.post("/regimes/detect", response_model=schemas.RegimeOut)
def detect_regime_endpoint(request: schemas.RegimeDetectRequest) -> schemas.RegimeOut:
    candles = _to_candles(request.market, request.timeframe, request.candles)
    if not candles:
        raise HTTPException(status_code=400, detail="candles must not be empty")
    window = MarketDataWindow(
        market=request.market,
        timeframe=request.timeframe,
        as_of=candles[-1].close_time,
        candles=tuple(candles),
    )
    quality = validate_market_data(window, min_candles=1, max_staleness_seconds=1e12)
    if not quality.ok:
        raise HTTPException(status_code=422, detail=f"{quality.issue}: {quality.detail}")
    features = compute_features(window)
    result = detect_regime(features)
    return schemas.RegimeOut(
        regime=result.regime,
        reason=result.reason,
        adx=result.adx,
        atr_pct=result.atr_pct,
    )


@router.post("/backtests/run", response_model=schemas.BacktestResponse)
def run_backtest_endpoint(
    strategy_id: str, request: schemas.BacktestRequest
) -> schemas.BacktestResponse:
    registry = default_registry()
    try:
        cls = registry.get(strategy_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    config = build_config(
        cls.parameter_specs(),
        strategy_id=strategy_id,
        strategy_version="v1",
        overrides=request.parameter_overrides,
    )
    strategy = cls(config)
    candles = _to_candles(request.market, request.timeframe, request.candles)

    try:
        result = run_backtest(
            strategy,
            candles,
            market=request.market,
            timeframe=request.timeframe,
            config=BacktestConfig(
                starting_equity=request.starting_equity,
                costs=TransactionCostConfig(
                    fee_bps=request.fee_bps, slippage_bps=request.slippage_bps
                ),
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    m = result.metrics
    return schemas.BacktestResponse(
        strategy_id=result.strategy_id,
        strategy_version=result.strategy_version,
        market=result.market,
        timeframe=result.timeframe,
        trade_count=len(result.trades),
        signal_count=len(result.signals),
        metrics=schemas.BacktestMetricsOut(
            trade_count=m.trade_count,
            total_net_pnl=m.total_net_pnl,
            total_return_pct=m.total_return_pct,
            win_rate=m.win_rate,
            profit_factor=m.profit_factor,
            max_drawdown_pct=m.max_drawdown_pct,
            sharpe_ratio=m.sharpe_ratio,
            sortino_ratio=m.sortino_ratio,
            average_trade_pnl=m.average_trade_pnl,
            expectancy=m.expectancy,
            average_holding_period_seconds=m.average_holding_period_seconds,
            total_fees=m.total_fees,
            total_slippage=m.total_slippage,
            benchmark_buy_and_hold_return_pct=m.benchmark_buy_and_hold_return_pct,
            benchmark_cash_return_pct=cash_benchmark_return_pct(),
            by_regime=[
                schemas.RegimeMetricsOut(
                    regime=rm.regime,
                    trade_count=rm.trade_count,
                    win_rate=rm.win_rate,
                    total_net_pnl=rm.total_net_pnl,
                    average_return_pct=rm.average_return_pct,
                )
                for rm in m.by_regime.values()
            ],
        ),
    )
