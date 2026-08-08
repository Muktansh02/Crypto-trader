from __future__ import annotations

from decimal import Decimal

import pytest

from app.execution.slippage import (
    FixedPercentageSlippageModel,
    SizeAdjustedSlippageModel,
    VolatilityAdjustedSlippageModel,
    apply_slippage,
)


def test_fixed_percentage_is_constant():
    model = FixedPercentageSlippageModel(slippage_pct=Decimal("0.001"))
    assert model.compute_slippage_pct(
        requested_quantity=Decimal(1), reference_price=Decimal(100)
    ) == Decimal("0.001")
    assert model.compute_slippage_pct(
        requested_quantity=Decimal(1000), reference_price=Decimal(100)
    ) == Decimal("0.001")


def test_volatility_adjusted_scales_with_volatility():
    model = VolatilityAdjustedSlippageModel(
        base_pct=Decimal("0.0003"), volatility_multiplier=Decimal("0.5")
    )
    low_vol = model.compute_slippage_pct(recent_volatility_pct=Decimal("0.01"))
    high_vol = model.compute_slippage_pct(recent_volatility_pct=Decimal("0.10"))
    assert high_vol > low_vol
    assert model.compute_slippage_pct(recent_volatility_pct=None) == Decimal("0.0003")


def test_size_adjusted_scales_with_participation():
    model = SizeAdjustedSlippageModel(
        base_pct=Decimal("0.0002"), size_impact_coefficient=Decimal("1")
    )
    small = model.compute_slippage_pct(
        requested_quantity=Decimal(1), typical_liquidity=Decimal(1000)
    )
    large = model.compute_slippage_pct(
        requested_quantity=Decimal(500), typical_liquidity=Decimal(1000)
    )
    assert large > small
    # no liquidity info -> falls back to base_pct only
    assert model.compute_slippage_pct(
        requested_quantity=Decimal(1), typical_liquidity=None
    ) == Decimal("0.0002")


def test_apply_slippage_direction():
    reference = Decimal(100)
    buy_price = apply_slippage(reference, Decimal("0.01"), is_buy=True)
    sell_price = apply_slippage(reference, Decimal("0.01"), is_buy=False)
    assert buy_price == Decimal("101.00")
    assert sell_price == Decimal("99.00")
    assert buy_price > reference > sell_price


def test_apply_slippage_rejects_negative():
    with pytest.raises(ValueError):
        apply_slippage(Decimal(100), Decimal("-0.01"), is_buy=True)
