from __future__ import annotations

from app.domain.position import flat_position
from app.domain.signal import Signal, SignalAction, SignalStrength
from app.forecasting.baselines import BaselineForecastModel
from app.forecasting.filter import ForecastFilterConfig
from app.forecasting.market_data_adapter import to_market_data_window
from app.forecasting.schema import ForecastHorizon
from app.forecasting.trading_evaluation import ForecastAwareStrategy
from app.strategies.base import ParameterSpec, StrategyContext, build_config
from app.strategies.market_types import Timeframe
from tests.unit.test_forecasting_lookahead import _domain_candles


class _FixedActionStrategy:
    """Minimal fake `IStrategy`: always returns the same configured action,
    regardless of context/features. Enough to drive `ForecastAwareStrategy`
    without depending on any real reference strategy's threshold logic."""

    STRATEGY_ID = "fixed-action-fake"
    required_timeframes = (Timeframe.H1,)
    preferred_regimes = ()
    min_history_candles = 1

    def __init__(self, action: SignalAction) -> None:
        self._action = action
        self.config = build_config([], strategy_id=self.STRATEGY_ID, strategy_version="v1")

    @property
    def strategy_id(self) -> str:
        return self.STRATEGY_ID

    @property
    def strategy_version(self) -> str:
        return "v1"

    @classmethod
    def parameter_specs(cls) -> list[ParameterSpec]:
        return []

    def initialize(self) -> None:
        pass

    def calculate_features(self, window):
        from app.strategies.features.pipeline import compute_features

        return compute_features(window)

    def generate_signal(self, context: StrategyContext, features) -> Signal:
        return Signal(
            timestamp=context.as_of,
            data_timestamp=context.as_of,
            market=context.primary_market,
            timeframe=Timeframe.H1,
            strategy_id=self.STRATEGY_ID,
            strategy_version="v1",
            action=self._action,
            strength=SignalStrength(strength=1.0, model_confidence=1.0),
            reason="fixed for test",
        )


def _context_and_window():
    candles = _domain_candles(70)
    strategy_candles = to_market_data_window(candles).candles
    from app.strategies.market_types import MarketDataWindow

    window = MarketDataWindow(
        market="BTC-USDT",
        timeframe=Timeframe.H1,
        as_of=strategy_candles[-1].close_time,
        candles=strategy_candles,
    )
    context = StrategyContext(
        as_of=window.as_of,
        primary_market="BTC-USDT",
        windows={Timeframe.H1: window},
        position=flat_position("BTC-USDT"),
        config=build_config([], strategy_id="fixed-action-fake", strategy_version="v1"),
    )
    return context, window


def test_forecast_aware_strategy_passes_through_hold_untouched():
    inner = _FixedActionStrategy(SignalAction.HOLD)
    model = BaselineForecastModel("naive")
    model.initialize()
    wrapped = ForecastAwareStrategy(inner, model, horizon=ForecastHorizon.H1)
    wrapped.initialize()

    context, window = _context_and_window()
    features = wrapped.calculate_features(window)
    signal = wrapped.generate_signal(context, features)
    assert signal.action == SignalAction.HOLD


def test_forecast_aware_strategy_downgrades_to_hold_when_filter_rejects():
    inner = _FixedActionStrategy(SignalAction.BUY)
    model = BaselineForecastModel("naive")
    model.initialize()
    # min_expected_return_pct impossibly high -> naive (flat) forecast always REJECTs
    wrapped = ForecastAwareStrategy(
        inner,
        model,
        horizon=ForecastHorizon.H1,
        filter_config=ForecastFilterConfig(min_expected_return_pct=999.0),
    )
    wrapped.initialize()

    context, window = _context_and_window()
    features = wrapped.calculate_features(window)
    signal = wrapped.generate_signal(context, features)
    assert signal.action == SignalAction.HOLD
    assert "forecast filter REJECT" in signal.reason


def test_forecast_aware_strategy_passes_buy_through_when_filter_passes_and_agrees():
    inner = _FixedActionStrategy(SignalAction.BUY)

    class _AlwaysUpModel(BaselineForecastModel):
        def forecast(self, prepared_input, *, market, horizon):
            forecast = super().forecast(prepared_input, market=market, horizon=horizon)
            from app.forecasting.schema import ForecastDirection

            return forecast.model_copy(
                update={"direction": ForecastDirection.UP, "expected_return_pct": 5.0}
            )

    model = _AlwaysUpModel("naive")
    model.initialize()
    wrapped = ForecastAwareStrategy(
        inner,
        model,
        horizon=ForecastHorizon.H1,
        filter_config=ForecastFilterConfig(min_expected_return_pct=0.1),
    )
    wrapped.initialize()

    context, window = _context_and_window()
    features = wrapped.calculate_features(window)
    signal = wrapped.generate_signal(context, features)
    assert signal.action == SignalAction.BUY


def test_forecast_aware_strategy_downgrades_buy_when_forecast_direction_disagrees():
    inner = _FixedActionStrategy(SignalAction.BUY)

    class _AlwaysDownModel(BaselineForecastModel):
        def forecast(self, prepared_input, *, market, horizon):
            forecast = super().forecast(prepared_input, market=market, horizon=horizon)
            from app.forecasting.schema import ForecastDirection

            return forecast.model_copy(
                update={"direction": ForecastDirection.DOWN, "expected_return_pct": -5.0}
            )

    model = _AlwaysDownModel("naive")
    model.initialize()
    wrapped = ForecastAwareStrategy(
        inner,
        model,
        horizon=ForecastHorizon.H1,
        filter_config=ForecastFilterConfig(min_expected_return_pct=0.1),
    )
    wrapped.initialize()

    context, window = _context_and_window()
    features = wrapped.calculate_features(window)
    signal = wrapped.generate_signal(context, features)
    assert signal.action == SignalAction.HOLD
    assert "disagrees" in signal.reason


def test_forecast_aware_strategy_min_history_is_max_of_inner_and_model():
    inner = _FixedActionStrategy(SignalAction.HOLD)
    inner.min_history_candles = 5

    class _BigContextModel(BaselineForecastModel):
        def metadata(self):
            meta = super().metadata()
            return meta.model_copy(update={"required_context_length": 100})

    model = _BigContextModel("naive")
    wrapped = ForecastAwareStrategy(inner, model)
    assert wrapped.min_history_candles == 100


def test_forecast_aware_strategy_parameter_specs_returns_empty_list():
    assert ForecastAwareStrategy.parameter_specs() == []
