from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.risk import config as risk_config


def test_conservative_balanced_aggressive_construct_cleanly() -> None:
    for factory in (risk_config.conservative, risk_config.balanced, risk_config.aggressive):
        cfg = factory(100_000.0)
        assert cfg.max_total_trading_capital == 100_000.0
        assert cfg.version == 1


def test_aggressive_never_exceeds_hard_ceilings() -> None:
    cfg = risk_config.aggressive(100_000.0)
    assert cfg.risk_per_trade_pct <= risk_config.HARD_MAX_RISK_PER_TRADE_PCT
    assert cfg.max_portfolio_exposure_pct <= risk_config.HARD_MAX_PORTFOLIO_EXPOSURE_PCT
    assert cfg.max_single_asset_exposure_pct <= risk_config.HARD_MAX_SINGLE_ASSET_EXPOSURE_PCT
    assert cfg.max_drawdown_pct <= risk_config.HARD_MAX_DRAWDOWN_PCT
    assert cfg.cash_reserve_pct >= risk_config.HARD_MIN_CASH_RESERVE_PCT
    assert cfg.max_daily_loss <= 100_000.0 * risk_config.HARD_MAX_DAILY_LOSS_PCT_OF_CAPITAL


def test_conservative_is_strictly_tighter_than_aggressive() -> None:
    cons = risk_config.conservative(100_000.0)
    aggr = risk_config.aggressive(100_000.0)
    assert cons.risk_per_trade_pct < aggr.risk_per_trade_pct
    assert cons.max_portfolio_exposure_pct < aggr.max_portfolio_exposure_pct
    assert cons.cash_reserve_pct > aggr.cash_reserve_pct
    assert cons.max_drawdown_pct < aggr.max_drawdown_pct


@pytest.mark.parametrize(
    "overrides",
    [
        {"risk_per_trade_pct": risk_config.HARD_MAX_RISK_PER_TRADE_PCT + 0.01},
        {"max_portfolio_exposure_pct": risk_config.HARD_MAX_PORTFOLIO_EXPOSURE_PCT + 0.01},
        {"max_single_asset_exposure_pct": risk_config.HARD_MAX_SINGLE_ASSET_EXPOSURE_PCT + 0.01},
        {"max_drawdown_pct": risk_config.HARD_MAX_DRAWDOWN_PCT + 0.01},
        {"cash_reserve_pct": risk_config.HARD_MIN_CASH_RESERVE_PCT - 0.01},
    ],
)
def test_hard_ceilings_reject_even_custom_profiles(overrides: dict[str, float]) -> None:
    now = datetime.now(UTC)
    base = {
        "version": 1,
        "created_at": now,
        "updated_at": now,
        "actor": "system",
        "change_reason": "test",
        "max_total_trading_capital": 100_000.0,
    }
    base.update(overrides)
    with pytest.raises(ValueError):
        risk_config.RiskConfiguration(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "field_name,bad_value",
    [
        ("max_total_trading_capital", -1.0),
        ("max_total_trading_capital", float("nan")),
        ("max_total_trading_capital", float("inf")),
        ("max_portfolio_exposure_pct", 1.5),
        ("max_portfolio_exposure_pct", -0.1),
        ("risk_per_trade_pct", -0.01),
        ("max_open_positions", -1),
    ],
)
def test_invalid_values_are_rejected(field_name: str, bad_value: object) -> None:
    now = datetime.now(UTC)
    base = {
        "version": 1,
        "created_at": now,
        "updated_at": now,
        "actor": "system",
        "change_reason": "test",
        "max_total_trading_capital": 100_000.0,
    }
    base[field_name] = bad_value
    with pytest.raises(ValueError):
        risk_config.RiskConfiguration(**base)  # type: ignore[arg-type]


def test_per_trade_capital_cannot_exceed_total_capital() -> None:
    now = datetime.now(UTC)
    with pytest.raises(ValueError):
        risk_config.RiskConfiguration(
            version=1,
            created_at=now,
            updated_at=now,
            actor="system",
            change_reason="test",
            max_total_trading_capital=1000.0,
            max_per_trade_capital=2000.0,
        )


def test_revise_requires_actor_and_reason() -> None:
    cfg = risk_config.conservative(100_000.0)
    with pytest.raises(ValueError):
        cfg.revise(actor="", reason="x")
    with pytest.raises(ValueError):
        cfg.revise(actor="admin", reason="")


def test_revise_increments_version_and_preserves_created_at() -> None:
    cfg = risk_config.conservative(100_000.0)
    revised = cfg.revise(actor="admin", reason="widen limit", max_daily_loss=2000.0)
    assert revised.version == cfg.version + 1
    assert revised.created_at == cfg.created_at
    assert revised.actor == "admin"
    assert revised.change_reason == "widen limit"
    assert revised.max_daily_loss == 2000.0
    # unrelated fields untouched
    assert revised.max_total_trading_capital == cfg.max_total_trading_capital


def test_strategy_allocations_cannot_exceed_deployable_fraction() -> None:
    now = datetime.now(UTC)
    with pytest.raises(ValueError):
        risk_config.RiskConfiguration(
            version=1,
            created_at=now,
            updated_at=now,
            actor="system",
            change_reason="test",
            max_total_trading_capital=100_000.0,
            cash_reserve_pct=0.5,
            strategy_allocations={"a": 0.4, "b": 0.3},  # sums to 0.7 > (1-0.5)
        )


def test_min_risk_reward_ratio_floor_enforced() -> None:
    now = datetime.now(UTC)
    with pytest.raises(ValueError):
        risk_config.RiskConfiguration(
            version=1,
            created_at=now,
            updated_at=now,
            actor="system",
            change_reason="test",
            max_total_trading_capital=100_000.0,
            min_risk_reward_ratio=0.1,
        )


def test_live_trading_categorically_disabled() -> None:
    assert risk_config.LIVE_TRADING_ENABLED is False
    assert risk_config.DEMO_ONLY is True
