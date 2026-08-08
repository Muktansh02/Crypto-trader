from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from app.research.config import ExperimentConfig, RiskSpec, StrategySpec, config_fingerprint


def make_config(**overrides) -> ExperimentConfig:
    defaults = dict(
        experiment_id="exp-1",
        name="test",
        market_universe=("BTC-USDT",),
        timeframe="1h",
        start=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
        end=dt.datetime(2025, 2, 1, tzinfo=dt.UTC),
        strategy=StrategySpec(strategy_id="baseline-no-trade"),
    )
    defaults.update(overrides)
    return ExperimentConfig(**defaults)


class TestExperimentConfigValidation:
    def test_valid_config_constructs(self):
        config = make_config()
        assert config.experiment_id == "exp-1"

    def test_rejects_start_after_end(self):
        with pytest.raises(ValidationError):
            make_config(
                start=dt.datetime(2025, 3, 1, tzinfo=dt.UTC),
                end=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
            )

    def test_rejects_empty_market_universe(self):
        with pytest.raises(ValidationError):
            make_config(market_universe=())

    def test_rejects_non_positive_capital(self):
        with pytest.raises(ValidationError):
            make_config(initial_capital="-100")

    def test_rejects_capital_deployed_over_100pct(self):
        with pytest.raises(ValidationError):
            RiskSpec(max_capital_deployed_pct="101")

    def test_config_is_frozen(self):
        config = make_config()
        with pytest.raises(ValidationError):
            config.name = "changed"

    def test_config_has_no_live_trading_field(self):
        config = make_config()
        assert not hasattr(config, "live_trading_enabled")
        assert "live_trading" not in config.model_dump()

    def test_extra_fields_rejected(self):
        with pytest.raises(ValidationError):
            make_config(not_a_real_field=True)


class TestConfigFingerprint:
    def test_identical_config_produces_identical_fingerprint(self):
        a = make_config()
        b = make_config()
        assert config_fingerprint(a) == config_fingerprint(b)

    def test_different_strategy_parameters_produce_different_fingerprint(self):
        a = make_config(strategy=StrategySpec(strategy_id="baseline-no-trade", parameters={}))
        b = make_config(strategy=StrategySpec(strategy_id="baseline-no-trade", parameters={"x": 1}))
        assert config_fingerprint(a) != config_fingerprint(b)

    def test_fingerprint_ignores_experiment_id_and_name(self):
        a = make_config(experiment_id="exp-a", name="Name A")
        b = make_config(experiment_id="exp-b", name="Name B")
        assert config_fingerprint(a) == config_fingerprint(b)
