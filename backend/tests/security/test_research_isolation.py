"""CRITICAL SAFETY TEST (task spec): the Research Lab package
(`app/research/`) must never reach a live exchange, a stored credential, or
the disabled live-execution path — mirrors the pattern already established
for `app.strategies`/`app.forecasting`/`app.ai_advisory`/`app.risk`
(`tests/security/test_no_live_execution.py` et al.)."""

from __future__ import annotations

from pathlib import Path

from app.core.config import get_settings
from app.research.security_guard import assert_no_forbidden_imports_in_research

RESEARCH_PACKAGE_DIR = Path(__file__).resolve().parents[2] / "app" / "research"


def test_research_package_has_no_forbidden_imports():
    violations = assert_no_forbidden_imports_in_research(RESEARCH_PACKAGE_DIR)
    assert violations == [], "\n".join(str(v) for v in violations)


def test_live_trading_is_hard_clamped_false():
    # Defense in depth, same assertion every other layer's security suite
    # makes — the research lab has its own additional runtime check in
    # app/research/runner.py::_assert_experiment_is_safe.
    settings = get_settings()
    assert settings.live_trading_enabled is False


def test_experiment_config_cannot_authorize_over_100pct_capital():
    import datetime as dt

    import pytest
    from pydantic import ValidationError

    from app.research.config import ExperimentConfig, RiskSpec, StrategySpec

    with pytest.raises(ValidationError):
        ExperimentConfig(
            experiment_id="x",
            name="x",
            market_universe=("BTC-USDT",),
            timeframe="1h",
            start=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
            end=dt.datetime(2025, 2, 1, tzinfo=dt.UTC),
            strategy=StrategySpec(strategy_id="baseline-no-trade"),
            risk=RiskSpec(max_capital_deployed_pct="150"),
        )


def test_experiment_runner_rejects_live_trading_and_oversized_capital():
    import datetime as dt

    import pytest

    from app.research.config import ExperimentConfig, StrategySpec
    from app.research.runner import ExperimentSecurityError, _assert_experiment_is_safe

    config = ExperimentConfig(
        experiment_id="x",
        name="x",
        market_universe=("BTC-USDT",),
        timeframe="1h",
        start=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
        end=dt.datetime(2025, 2, 1, tzinfo=dt.UTC),
        strategy=StrategySpec(strategy_id="baseline-no-trade"),
    )
    # a safe config passes without raising
    _assert_experiment_is_safe(config)

    # `ExperimentConfig` itself is frozen, but nested `RiskSpec` is not —
    # mutate it in place to simulate a theoretically-tampered config
    # reaching the runtime backstop. The structural guarantee (no such
    # value can be set via normal construction) is covered by the test
    # above; this proves the runtime assertion also independently holds as
    # defense in depth.
    tampered = config.model_copy()
    tampered.risk.max_capital_deployed_pct = 999
    with pytest.raises(ExperimentSecurityError):
        _assert_experiment_is_safe(tampered)
