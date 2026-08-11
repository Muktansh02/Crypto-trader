"""End-to-end smoke test: every ablation variant (A-F) must run to
completion without error over the same historical window, using a real
Strategy Engine reference strategy (not just a `baselines.py` stand-in) —
this is what actually exercises the forecast (C), LLM (D/E), and full
Risk Engine (F) wiring in `pipeline.py`/`llm_replay.py`/`risk_adapter.py`
that the narrower `test_research_critical.py` tests (variant A only) don't
reach. Uses the offline `MockLLMProvider` (see `llm_replay.build_engine`)
— no network call, no cost."""

from __future__ import annotations

import datetime as dt
import random
from decimal import Decimal

from app.domain.market import Candle, CandleInterval
from app.research.ablation import run_ablation
from app.research.attribution import compute_component_attribution
from app.research.config import (
    ExperimentConfig,
    ExperimentVariant,
    ForecastSpec,
    LLMSpec,
    RiskSpec,
    StrategySpec,
)


def make_trending_candles(n: int) -> list[Candle]:
    """A mild upward random walk with enough bars to clear
    `TrendFollowingStrategy.min_history_candles` (60) — deterministic
    (seeded) so this test is itself reproducible."""
    rng = random.Random(7)
    start = dt.datetime(2025, 1, 1, tzinfo=dt.UTC)
    price = 100.0
    candles = []
    for i in range(n):
        price = max(1.0, price + rng.uniform(-1.0, 1.2))
        p = Decimal(str(round(price, 4)))
        candles.append(
            Candle(
                exchange="coindcx",
                symbol="BTC-USDT",
                interval=CandleInterval.ONE_HOUR,
                open_time=start + dt.timedelta(hours=i),
                open=p,
                high=p + Decimal("2"),
                low=max(p - Decimal("2"), Decimal("0.01")),
                close=p,
                volume=Decimal(10_000_000),
            )
        )
    return candles


def full_ablation_config() -> ExperimentConfig:
    return ExperimentConfig(
        experiment_id="exp-smoke-full-ablation",
        name="smoke test",
        market_universe=("BTC-USDT",),
        timeframe=CandleInterval.ONE_HOUR,
        start=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
        end=dt.datetime(2025, 1, 10, tzinfo=dt.UTC),
        strategy=StrategySpec(strategy_id="trend-following", parameters={}),
        forecast=ForecastSpec(model_id="baseline-drift", horizon_steps=1),
        llm=LLMSpec(use_real_provider=False),
        risk=RiskSpec(max_position_size_pct=Decimal(20), max_capital_deployed_pct=Decimal(50)),
        initial_capital=Decimal(100000),
        variants=(
            ExperimentVariant.A_BASELINE,
            ExperimentVariant.B_STRATEGY,
            ExperimentVariant.C_STRATEGY_FORECAST,
            ExperimentVariant.D_STRATEGY_LLM,
            ExperimentVariant.E_STRATEGY_FORECAST_LLM,
            ExperimentVariant.F_FULL_RISK_CONTROLLED,
        ),
    )


class TestFullAblationSmoke:
    def test_every_variant_runs_to_completion(self):
        candles = make_trending_candles(90)
        config = full_ablation_config()

        result = run_ablation(config, candles)

        assert set(result.results.keys()) == set(config.variants)
        for variant, variant_result in result.results.items():
            assert variant_result.metrics.core.num_trades >= 0, variant
            # every variant must produce a real equity curve (the backtest
            # actually ran candle-by-candle), not an empty/failed run
            assert variant_result.final_capital is not None, variant

    def test_llm_cost_is_tracked_only_for_llm_consulting_variants(self):
        """Task spec §"Cost Analysis": LLM ON vs OFF cost must be
        measurable, even against the offline `MockLLMProvider` — cost is
        estimated from the configured model name, not which provider
        actually served the request (see `llm_replay.build_engine`)."""
        candles = make_trending_candles(90)
        config = full_ablation_config()

        result = run_ablation(config, candles)

        assert result.get(ExperimentVariant.A_BASELINE).llm_cost_usd == 0.0
        assert result.get(ExperimentVariant.B_STRATEGY).llm_cost_usd == 0.0
        assert result.get(ExperimentVariant.C_STRATEGY_FORECAST).llm_cost_usd == 0.0
        assert result.get(ExperimentVariant.D_STRATEGY_LLM).llm_cost_usd > 0.0
        assert result.get(ExperimentVariant.E_STRATEGY_FORECAST_LLM).llm_cost_usd > 0.0

        contributions = compute_component_attribution(result)
        llm_contribution = next(c for c in contributions if c.component == "llm")
        assert llm_contribution.llm_cost_usd_delta is not None
        assert llm_contribution.llm_cost_usd_delta > 0.0
        strategy_contribution = next(c for c in contributions if c.component == "strategy")
        assert strategy_contribution.llm_cost_usd_delta is None
