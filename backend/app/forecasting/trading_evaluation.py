"""Trading-relevant evaluation: incremental value test / ablation harness.

Per the task instructions: "Forecast accuracy alone is insufficient" and
"the forecasting model should be considered useful only if it provides
measurable incremental value" over a strategy that doesn't use it. This
reuses the Strategy Engine's own no-look-ahead backtest runner
(`app.strategies.backtest.run_backtest`) rather than building a second one
— see `DECISIONS.md` for why the Strategy Engine and `app.backtesting`
still have two independent runners; this harness intentionally builds on
the Strategy Engine's, since that's the one whose `IStrategy` interface a
forecast-aware wrapper can sit in front of without touching execution.

Ablation scope: the task lists five combinations (strategy only / forecast
only / strategy+forecast / strategy+regime / strategy+forecast+regime).
Regime-compatibility filtering already exists unconditionally in
`run_backtest` (`SignalFilterChain`'s `compatible_regimes` check, wired
from `strategy.preferred_regimes`) — there is no "strategy without regime"
baseline to ablate against without changing the Strategy Engine itself, so
this harness's meaningful axis is specifically "with vs. without the
forecast filter" (`run_incremental_value_test`). "Forecast only" (no
strategy, forecast directly drives trades) is deliberately NOT offered —
that would mean the forecast model triggers trades unmediated by a
strategy/signal layer, which CLAUDE.md's task instructions explicitly
forbid ("DO NOT allow the ML model to bypass strategies").
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.signal import Signal, SignalAction
from app.forecasting.filter import FilterVerdict, ForecastFilter, ForecastFilterConfig
from app.forecasting.interface import ForecastModel, ForecastValidationError
from app.forecasting.schema import ForecastDirection, ForecastHorizon, ForecastStatus
from app.strategies.backtest import BacktestConfig, BacktestResult, run_backtest
from app.strategies.base import FeatureSet, IStrategy, StrategyContext
from app.strategies.market_types import Candle, MarketDataWindow, Timeframe


class ForecastAwareStrategy(IStrategy):
    """Wraps an existing `IStrategy`, consulting a `ForecastModel` alongside
    it. The wrapped strategy remains the sole source of BUY/SELL/CLOSE
    decisions — the forecast can only downgrade a trade-opening signal to
    HOLD (when the `ForecastFilter` verdict is REJECT, or the forecast's
    direction actively disagrees with the signal's), never originate or
    upgrade one. This is the "forecast as an additional filter, never a
    bypass" boundary from the task instructions, enforced structurally:
    this class has no method that touches `app.execution`/`app.exchanges`.
    """

    STRATEGY_ID = "forecast-aware-wrapper"

    def __init__(
        self,
        inner: IStrategy,
        model: ForecastModel,
        *,
        horizon: ForecastHorizon = ForecastHorizon.H1,
        filter_config: ForecastFilterConfig | None = None,
        require_direction_agreement: bool = True,
    ) -> None:
        self._inner = inner
        self._model = model
        self._horizon = horizon
        self._filter = ForecastFilter(filter_config or ForecastFilterConfig())
        self._require_direction_agreement = require_direction_agreement
        self._initialized = False

        # Plain instance attributes (matching IStrategy's own base-class
        # attribute shapes), not properties: `config` in particular is set
        # as a writable instance attribute by IStrategy.__init__, which this
        # wrapper deliberately doesn't call (its constructor signature
        # differs) — mirroring that as a property instead would make it
        # read-only and break structural compatibility.
        self.required_timeframes = inner.required_timeframes
        self.preferred_regimes = inner.preferred_regimes
        self.min_history_candles = max(
            inner.min_history_candles, model.metadata().required_context_length
        )
        self.config = inner.config

    @property
    def strategy_id(self) -> str:
        return self._inner.strategy_id

    @property
    def strategy_version(self) -> str:
        return f"{self._inner.strategy_version}+forecast:{self._model.metadata().model_version}"

    @classmethod
    def parameter_specs(cls) -> list:
        # This wrapper is constructed directly around an already-configured
        # inner strategy instance, never built from the registry's
        # classmethod-driven `parameter_specs()` -> `build_config()` flow
        # (see app/api/v1/strategy_routes.py) — nothing calls this in normal
        # use. Implemented only to satisfy `IStrategy`'s ABC contract.
        return []

    def initialize(self) -> None:
        self._inner.initialize()
        self._model.initialize()
        self._initialized = True

    def calculate_features(self, window: MarketDataWindow) -> FeatureSet:
        return self._inner.calculate_features(window)

    def generate_signal(self, context: StrategyContext, features: FeatureSet) -> Signal:
        signal = self._inner.generate_signal(context, features)
        if signal.action not in (SignalAction.BUY, SignalAction.SELL):
            return signal

        window = context.windows.get(self._inner.required_timeframes[0])
        if window is None:
            return signal

        try:
            self._model.validate_input(window, self._horizon)
            prepared = self._model.prepare_input(window)
            forecast = self._model.forecast(
                prepared, market=context.primary_market, horizon=self._horizon
            )
        except ForecastValidationError:
            return signal  # insufficient/stale data for a forecast: fall back to strategy alone

        verdict = self._filter.evaluate(forecast, now_timestamp=context.as_of)
        if verdict.verdict == FilterVerdict.REJECT:
            return signal.model_copy(
                update={
                    "action": SignalAction.HOLD,
                    "reason": f"{signal.reason} | forecast filter REJECT: {verdict.reasons}",
                }
            )

        if self._require_direction_agreement and forecast.status == ForecastStatus.SUCCESS:
            wants_up = signal.action == SignalAction.BUY
            forecast_says_up = forecast.direction == ForecastDirection.UP
            forecast_says_down = forecast.direction == ForecastDirection.DOWN
            disagrees = (wants_up and forecast_says_down) or (not wants_up and forecast_says_up)
            if disagrees:
                return signal.model_copy(
                    update={
                        "action": SignalAction.HOLD,
                        "reason": f"{signal.reason} | forecast direction disagrees "
                        f"({forecast.direction.value if forecast.direction else 'n/a'})",
                    }
                )

        return signal


@dataclass(frozen=True)
class IncrementalValueResult:
    baseline: BacktestResult
    with_forecast: BacktestResult

    @property
    def return_delta_pct(self) -> float:
        return self.with_forecast.metrics.total_return_pct - self.baseline.metrics.total_return_pct

    @property
    def sharpe_delta(self) -> float | None:
        a, b = self.baseline.metrics.sharpe_ratio, self.with_forecast.metrics.sharpe_ratio
        return None if a is None or b is None else b - a

    @property
    def max_drawdown_delta_pct(self) -> float:
        return self.with_forecast.metrics.max_drawdown_pct - self.baseline.metrics.max_drawdown_pct

    @property
    def trade_count_delta(self) -> int:
        return self.with_forecast.metrics.trade_count - self.baseline.metrics.trade_count

    def summary(self) -> dict[str, object]:
        return {
            "baseline_return_pct": self.baseline.metrics.total_return_pct,
            "with_forecast_return_pct": self.with_forecast.metrics.total_return_pct,
            "return_delta_pct": self.return_delta_pct,
            "baseline_sharpe": self.baseline.metrics.sharpe_ratio,
            "with_forecast_sharpe": self.with_forecast.metrics.sharpe_ratio,
            "sharpe_delta": self.sharpe_delta,
            "baseline_max_drawdown_pct": self.baseline.metrics.max_drawdown_pct,
            "with_forecast_max_drawdown_pct": self.with_forecast.metrics.max_drawdown_pct,
            "max_drawdown_delta_pct": self.max_drawdown_delta_pct,
            "baseline_trade_count": self.baseline.metrics.trade_count,
            "with_forecast_trade_count": self.with_forecast.metrics.trade_count,
            "baseline_win_rate": self.baseline.metrics.win_rate,
            "with_forecast_win_rate": self.with_forecast.metrics.win_rate,
            "baseline_profit_factor": self.baseline.metrics.profit_factor,
            "with_forecast_profit_factor": self.with_forecast.metrics.profit_factor,
        }


def run_incremental_value_test(
    strategy: IStrategy,
    model: ForecastModel,
    candles: list[Candle],
    *,
    market: str,
    timeframe: Timeframe,
    backtest_config: BacktestConfig | None = None,
    horizon: ForecastHorizon = ForecastHorizon.H1,
    filter_config: ForecastFilterConfig | None = None,
) -> IncrementalValueResult:
    """Runs the same strategy, over the same candles, twice: once
    unmodified (baseline) and once wrapped with `ForecastAwareStrategy`
    (with_forecast). Both runs share the exact same no-look-ahead walk in
    `run_backtest` — only whether a forecast can downgrade a signal to HOLD
    differs. The forecast model performs genuine per-bar inference in the
    with_forecast run (task instructions: "Historical backtests must
    simulate inference at each historical timestamp")."""
    baseline = run_backtest(
        strategy, candles, market=market, timeframe=timeframe, config=backtest_config
    )

    wrapped = ForecastAwareStrategy(strategy, model, horizon=horizon, filter_config=filter_config)
    with_forecast = run_backtest(
        wrapped, candles, market=market, timeframe=timeframe, config=backtest_config
    )

    return IncrementalValueResult(baseline=baseline, with_forecast=with_forecast)
