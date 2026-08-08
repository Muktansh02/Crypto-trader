from __future__ import annotations

from app.domain.risk import SizingMethod
from app.risk import position_sizing as sizing


def test_fixed_capital_basic() -> None:
    assert sizing.fixed_capital(1000.0, 100.0) == 10.0
    assert sizing.fixed_capital(0.0, 100.0) == 0.0
    assert sizing.fixed_capital(1000.0, 0.0) == 0.0


def test_risk_per_trade_matches_worked_example() -> None:
    # RISK_ENGINE.md worked example: capital=100_000, risk=1%, entry=100, stop=95
    # -> risk/unit=5 -> qty=200
    qty = sizing.risk_per_trade(100_000.0, 0.01, 100.0, 95.0)
    assert qty == 200.0


def test_risk_per_trade_zero_when_no_stop_distance() -> None:
    assert sizing.risk_per_trade(100_000.0, 0.01, 100.0, 100.0) == 0.0


def test_atr_based_sizing() -> None:
    qty = sizing.atr_based(100_000.0, 0.01, atr=2.5, atr_multiplier=2.0)
    assert qty == 1000.0 / (2.5 * 2.0)


def test_volatility_adjusted_only_ever_shrinks() -> None:
    base = 100.0
    # higher than target -> shrink
    shrunk = sizing.volatility_adjusted(base, atr_pct=8.0, target_atr_pct=2.0)
    assert shrunk < base
    # lower than target -> never scaled up beyond base
    same = sizing.volatility_adjusted(base, atr_pct=1.0, target_atr_pct=2.0)
    assert same == base


def test_confidence_adjusted_bounds() -> None:
    base = 100.0
    full = sizing.confidence_adjusted(base, confidence=1.0, min_multiplier=0.25)
    zero_conf = sizing.confidence_adjusted(base, confidence=0.0, min_multiplier=0.25)
    assert full == base
    assert zero_conf == base * 0.25  # never zero, and never unlimited from confidence=100%


def test_liquidity_adjusted_caps_to_volume_fraction() -> None:
    capped = sizing.liquidity_adjusted(
        1000.0, recent_volume=1000.0, max_pct_of_volume=0.05, price=1.0
    )
    assert capped == 50.0
    uncapped = sizing.liquidity_adjusted(
        10.0, recent_volume=1000.0, max_pct_of_volume=0.05, price=1.0
    )
    assert uncapped == 10.0


def test_select_position_size_picks_the_minimum_candidate() -> None:
    inputs = sizing.SizingInputs(
        entry_price=100.0,
        stop_loss=95.0,
        available_capital=100_000.0,
        max_per_trade_capital=100_000.0,
        max_position_notional=0.0,
        risk_per_trade_pct=0.01,
        atr=None,
        atr_multiplier=2.0,
        volatility_target_atr_pct=2.0,
        atr_pct=None,
        confidence=1.0,
        min_confidence_multiplier=0.25,
        recent_volume=None,
        max_pct_of_recent_volume=0.05,
        remaining_exposure_capacity=1_000_000.0,
    )
    result = sizing.select_position_size(inputs)
    # risk-per-trade candidate (200) should be the binding constraint vs.
    # fixed-capital candidate (100_000/100 = 1000)
    assert result.quantity == 200.0
    assert result.method == SizingMethod.RISK_PER_TRADE


def test_select_position_size_respects_notional_cap() -> None:
    inputs = sizing.SizingInputs(
        entry_price=100.0,
        stop_loss=None,
        available_capital=100_000.0,
        max_per_trade_capital=100_000.0,
        max_position_notional=500.0,  # much smaller than any other cap
        risk_per_trade_pct=0.01,
        atr=None,
        atr_multiplier=2.0,
        volatility_target_atr_pct=2.0,
        atr_pct=None,
        confidence=1.0,
        min_confidence_multiplier=0.25,
        recent_volume=None,
        max_pct_of_recent_volume=0.05,
        remaining_exposure_capacity=1_000_000.0,
    )
    result = sizing.select_position_size(inputs)
    assert result.quantity == 5.0  # 500 / 100


def test_select_position_size_zero_when_entry_price_invalid() -> None:
    inputs = sizing.SizingInputs(
        entry_price=0.0,
        stop_loss=95.0,
        available_capital=100_000.0,
        max_per_trade_capital=100_000.0,
        max_position_notional=0.0,
        risk_per_trade_pct=0.01,
        atr=None,
        atr_multiplier=2.0,
        volatility_target_atr_pct=2.0,
        atr_pct=None,
        confidence=1.0,
        min_confidence_multiplier=0.25,
        recent_volume=None,
        max_pct_of_recent_volume=0.05,
        remaining_exposure_capacity=1_000_000.0,
    )
    result = sizing.select_position_size(inputs)
    assert result.quantity == 0.0
    assert result.method is None
