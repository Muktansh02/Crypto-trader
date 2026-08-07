from __future__ import annotations

from decimal import Decimal

from app.risk.interface import BasicDemoRiskGate, RiskCheckContext, RiskVerdict


def make_ctx(**overrides) -> RiskCheckContext:
    defaults = dict(
        account_id="acct-1",
        symbol="BTC-INR",
        side="buy",
        requested_quantity=Decimal(1),
        estimated_price=Decimal(100),
        available_cash=Decimal(10_000),
        available_asset_quantity=Decimal(0),
        portfolio_value=Decimal(10_000),
        current_position_value=Decimal(0),
        open_position_count=0,
        is_new_position=True,
        max_position_size_pct=Decimal(20),
        max_open_positions=10,
        max_capital_deployed_pct=Decimal(100),
    )
    defaults.update(overrides)
    return RiskCheckContext(**defaults)


def test_approves_within_limits():
    gate = BasicDemoRiskGate()
    decision = gate.evaluate(make_ctx())
    assert decision.verdict == RiskVerdict.APPROVED
    assert decision.allowed_quantity == Decimal(1)


def test_rejects_insufficient_cash():
    gate = BasicDemoRiskGate()
    decision = gate.evaluate(make_ctx(available_cash=Decimal(0)))
    assert decision.verdict == RiskVerdict.REJECTED


def test_reduces_when_cash_partially_insufficient():
    gate = BasicDemoRiskGate()
    # can only afford 0.5 BTC at price 100 with 50 cash
    decision = gate.evaluate(
        make_ctx(
            requested_quantity=Decimal(1), available_cash=Decimal(50), estimated_price=Decimal(100)
        )
    )
    assert decision.verdict == RiskVerdict.REDUCED
    assert decision.allowed_quantity == Decimal("0.5")


def test_rejects_insufficient_asset_on_sell():
    gate = BasicDemoRiskGate()
    decision = gate.evaluate(make_ctx(side="sell", available_asset_quantity=Decimal(0)))
    assert decision.verdict == RiskVerdict.REJECTED


def test_reduces_sell_to_available_asset_quantity():
    gate = BasicDemoRiskGate()
    decision = gate.evaluate(
        make_ctx(side="sell", requested_quantity=Decimal(2), available_asset_quantity=Decimal(1))
    )
    assert decision.verdict == RiskVerdict.REDUCED
    assert decision.allowed_quantity == Decimal(1)


def test_rejects_when_max_open_positions_reached():
    gate = BasicDemoRiskGate()
    decision = gate.evaluate(
        make_ctx(open_position_count=10, max_open_positions=10, is_new_position=True)
    )
    assert decision.verdict == RiskVerdict.REJECTED
    assert "max_open_positions" in decision.rules_fired


def test_does_not_block_adding_to_existing_position_when_at_open_positions_cap():
    gate = BasicDemoRiskGate()
    decision = gate.evaluate(
        make_ctx(
            open_position_count=10,
            max_open_positions=10,
            is_new_position=False,
            current_position_value=Decimal(100),
        )
    )
    assert (
        decision.verdict != RiskVerdict.REJECTED or "max_open_positions" not in decision.rules_fired
    )


def test_reduces_when_max_position_size_pct_would_be_exceeded():
    gate = BasicDemoRiskGate()
    # portfolio 10,000, max position size 10% => 1000 cap; already holding
    # 900 -> only 100 headroom -> 1 unit at price 100
    decision = gate.evaluate(
        make_ctx(
            max_position_size_pct=Decimal(10),
            current_position_value=Decimal(900),
            requested_quantity=Decimal(5),
            estimated_price=Decimal(100),
            available_cash=Decimal(10_000),
        )
    )
    assert decision.verdict == RiskVerdict.REDUCED
    assert decision.allowed_quantity == Decimal(1)


def test_rejects_when_position_already_at_max_size():
    gate = BasicDemoRiskGate()
    decision = gate.evaluate(
        make_ctx(
            max_position_size_pct=Decimal(10),
            current_position_value=Decimal(1000),
            portfolio_value=Decimal(10_000),
        )
    )
    assert decision.verdict == RiskVerdict.REJECTED


def test_never_increases_requested_quantity():
    gate = BasicDemoRiskGate()
    decision = gate.evaluate(
        make_ctx(requested_quantity=Decimal(1), available_cash=Decimal(1_000_000))
    )
    assert decision.allowed_quantity is not None
    assert decision.allowed_quantity <= Decimal(1)


def test_zero_or_negative_quantity_rejected():
    gate = BasicDemoRiskGate()
    decision = gate.evaluate(make_ctx(requested_quantity=Decimal(0)))
    assert decision.verdict == RiskVerdict.REJECTED
