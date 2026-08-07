from __future__ import annotations

import pytest

from app.strategies.base import ParameterSpec, ParameterType, StrategyStatus, build_config
from app.strategies.trend_following import TrendFollowingStrategy


def test_build_config_applies_defaults():
    config = build_config(
        TrendFollowingStrategy.parameter_specs(),
        strategy_id=TrendFollowingStrategy.STRATEGY_ID,
        strategy_version="v1",
    )
    assert config.get("ema_fast_period") == 12
    assert config.status == StrategyStatus.DRAFT


def test_build_config_rejects_unknown_parameter():
    with pytest.raises(ValueError, match="unknown parameters"):
        build_config(
            TrendFollowingStrategy.parameter_specs(),
            strategy_id=TrendFollowingStrategy.STRATEGY_ID,
            strategy_version="v1",
            overrides={"not_a_real_param": 1},
        )


def test_build_config_rejects_out_of_range_value():
    with pytest.raises(ValueError, match="maximum"):
        build_config(
            TrendFollowingStrategy.parameter_specs(),
            strategy_id=TrendFollowingStrategy.STRATEGY_ID,
            strategy_version="v1",
            overrides={"adx_threshold": 500.0},
        )


def test_build_config_rejects_wrong_type():
    with pytest.raises(ValueError, match="expected int"):
        build_config(
            TrendFollowingStrategy.parameter_specs(),
            strategy_id=TrendFollowingStrategy.STRATEGY_ID,
            strategy_version="v1",
            overrides={"ema_fast_period": "twelve"},
        )


def test_parameter_spec_validate_enforces_bounds():
    spec = ParameterSpec("x", ParameterType.FLOAT, 1.0, "desc", minimum=0.0, maximum=10.0)
    spec.validate(5.0)
    with pytest.raises(ValueError):
        spec.validate(11.0)


def test_two_versions_of_same_strategy_id_are_independently_configurable():
    v1 = build_config(
        TrendFollowingStrategy.parameter_specs(),
        strategy_id="trend-following",
        strategy_version="v1",
        overrides={"adx_threshold": 20.0},
    )
    v2 = build_config(
        TrendFollowingStrategy.parameter_specs(),
        strategy_id="trend-following",
        strategy_version="v2",
        overrides={"adx_threshold": 30.0},
    )
    assert v1.strategy_version != v2.strategy_version
    assert v1.get("adx_threshold") != v2.get("adx_threshold")


def test_registry_enable_disable_roundtrip():
    from app.strategies.registry import default_registry

    registry = default_registry()
    assert "trend-following" in registry.all_ids()
    assert registry.is_enabled("trend-following")
    registry.disable("trend-following")
    assert not registry.is_enabled("trend-following")
    registry.enable("trend-following")
    assert registry.is_enabled("trend-following")
