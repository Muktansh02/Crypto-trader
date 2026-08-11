"""`run_train_validation_test` (task spec §"Train / Validation / Test
Separation" / "Overfitting Detection"). Uses the `NO_TRADE` baseline so this
test is fast and deterministic — the point here is the split/wiring, not
strategy behavior (already covered by the ablation smoke test)."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.domain.market import Candle, CandleInterval
from app.research.config import ExperimentConfig, ExperimentVariant, StrategySpec, TrainValTestSpec
from app.research.overfitting import MIN_CANDLES_PER_SEGMENT, run_train_validation_test


def _candles(n: int) -> list[Candle]:
    start = dt.datetime(2025, 1, 1, tzinfo=dt.UTC)
    return [
        Candle(
            exchange="coindcx",
            symbol="BTC-USDT",
            interval=CandleInterval.ONE_HOUR,
            open_time=start + dt.timedelta(hours=i),
            open=Decimal(100),
            high=Decimal(102),
            low=Decimal(98),
            close=Decimal(101),
            volume=Decimal(1000),
        )
        for i in range(n)
    ]


def _config(**overrides) -> ExperimentConfig:
    defaults = dict(
        experiment_id="exp-overfitting-1",
        name="overfitting test",
        market_universe=("BTC-USDT",),
        timeframe=CandleInterval.ONE_HOUR,
        start=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
        end=dt.datetime(2025, 1, 10, tzinfo=dt.UTC),
        strategy=StrategySpec(strategy_id="baseline-no-trade"),
        overfitting_check=TrainValTestSpec(enabled=True),
    )
    defaults.update(overrides)
    return ExperimentConfig(**defaults)


class TestRunTrainValidationTest:
    def test_computes_metrics_for_each_sufficiently_sized_segment(self):
        # 60/20/20 split over 300 candles -> 180/60/60, all comfortably
        # above MIN_CANDLES_PER_SEGMENT.
        candles = _candles(300)
        config = _config()
        result = run_train_validation_test(config, ExperimentVariant.A_BASELINE, candles)

        assert result.train_metrics is not None
        assert result.validation_metrics is not None
        assert result.test_metrics is not None

    def test_undersized_segment_reports_none_rather_than_fabricating(self):
        # Too few candles for any segment to clear MIN_CANDLES_PER_SEGMENT.
        candles = _candles(MIN_CANDLES_PER_SEGMENT - 1)
        config = _config(end=dt.datetime(2025, 1, 2, tzinfo=dt.UTC))
        result = run_train_validation_test(config, ExperimentVariant.A_BASELINE, candles)

        assert result.train_metrics is None
        assert result.validation_metrics is None
        assert result.test_metrics is None

    def test_respects_configured_split_fractions(self):
        candles = _candles(300)
        config = _config(
            overfitting_check=TrainValTestSpec(
                enabled=True, train_frac=0.5, validation_frac=0.25, test_frac=0.25
            )
        )
        result = run_train_validation_test(config, ExperimentVariant.A_BASELINE, candles)
        # NO_TRADE baseline never trades, so every segment's metrics exist
        # but reflect a flat, unrealized equity curve — just confirming no
        # exception and non-None results for a segment sizing that still
        # clears MIN_CANDLES_PER_SEGMENT (75 candles each here).
        assert result.train_metrics is not None
        assert result.validation_metrics is not None
        assert result.test_metrics is not None
