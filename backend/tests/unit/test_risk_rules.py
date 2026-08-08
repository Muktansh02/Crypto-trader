from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.risk import RuleSeverity
from app.domain.signal import MarketRegime, SignalAction
from app.risk import config as risk_config
from app.risk import rules
from tests.fixtures.risk_helpers import EPOCH, make_context, make_position, make_signal


def _cfg() -> risk_config.RiskConfiguration:
    return risk_config.conservative(100_000.0, actor="test", reason="test")


def test_data_quality_passes_for_a_valid_context() -> None:
    # RiskDecisionContext itself already rejects non-positive/NaN prices at
    # construction (pydantic `Field(gt=0)`) -- this asserts the gate doesn't
    # false-positive on ordinary valid input.
    ctx = make_context(current_price=100.0)
    violations = rules.check_data_quality(ctx, _cfg())
    assert violations == []


def test_data_quality_flags_stale_market_data() -> None:
    ctx = make_context(market_data_timestamp=EPOCH - timedelta(hours=1))
    violations = rules.check_data_quality(ctx, _cfg())
    assert any(v.rule_id == "DATA_STALE_MARKET" for v in violations)


def test_data_quality_flags_inconsistent_portfolio_state() -> None:
    ctx = make_context()
    ctx = ctx.model_copy(update={"portfolio_state_consistent": False})
    violations = rules.check_data_quality(ctx, _cfg())
    assert any(v.rule_id == "DATA_PORTFOLIO_INCONSISTENT" for v in violations)


def test_data_quality_ignores_absent_optional_sources() -> None:
    # forecast/llm timestamps not supplied -> no violation (Phase 8/9 don't exist yet)
    ctx = make_context()
    violations = rules.check_data_quality(ctx, _cfg())
    assert violations == []


def test_short_not_allowed_when_flat() -> None:
    signal = make_signal(action=SignalAction.SELL)
    ctx = make_context(signal=signal, position=make_position())
    violation = rules.check_short_not_allowed(ctx)
    assert violation is not None
    assert violation.rule_id == "SHORT_NOT_SUPPORTED"


def test_sell_with_open_long_is_not_a_short() -> None:
    from app.domain.position import PositionSide

    signal = make_signal(action=SignalAction.SELL)
    ctx = make_context(signal=signal, position=make_position(side=PositionSide.LONG, quantity=1.0))
    assert rules.check_short_not_allowed(ctx) is None


def test_stop_loss_required_for_buy() -> None:
    signal = make_signal(action=SignalAction.BUY, stop_loss=None, take_profit=None)
    ctx = make_context(signal=signal)
    violation = rules.validate_stop_loss(ctx, _cfg())
    assert violation is not None
    assert violation.rule_id == "STOP_LOSS_REQUIRED"


def test_stop_loss_not_required_when_explicitly_allowed() -> None:
    signal = make_signal(action=SignalAction.BUY, stop_loss=None, take_profit=None)
    ctx = make_context(signal=signal, allow_missing_stop_loss=True)
    assert rules.validate_stop_loss(ctx, _cfg()) is None


def test_stop_loss_must_be_below_entry_for_buy() -> None:
    signal = make_signal(action=SignalAction.BUY, stop_loss=105.0)
    ctx = make_context(signal=signal, current_price=100.0)
    violation = rules.validate_stop_loss(ctx, _cfg())
    assert violation is not None
    assert violation.rule_id == "STOP_LOSS_INVALID_DIRECTION"


def test_take_profit_must_be_above_entry_for_buy() -> None:
    signal = make_signal(action=SignalAction.BUY, stop_loss=95.0, take_profit=90.0)
    ctx = make_context(signal=signal, current_price=100.0)
    violation = rules.validate_take_profit(ctx)
    assert violation is not None
    assert violation.rule_id == "TAKE_PROFIT_INVALID_DIRECTION"


def test_risk_reward_below_minimum_flagged() -> None:
    # entry=100, stop=95 (risk=5), take_profit=102 (reward=2) -> RR=0.4
    signal = make_signal(action=SignalAction.BUY, stop_loss=95.0, take_profit=102.0)
    ctx = make_context(signal=signal, current_price=100.0)
    cfg = risk_config.conservative(100_000.0, actor="t", reason="t")
    violation = rules.check_risk_reward(ctx, cfg)
    assert violation is not None
    assert violation.rule_id == "RISK_REWARD_BELOW_MINIMUM"


def test_risk_reward_none_when_no_take_profit() -> None:
    signal = make_signal(action=SignalAction.BUY, stop_loss=95.0, take_profit=None)
    ctx = make_context(signal=signal, current_price=100.0)
    cfg = risk_config.conservative(100_000.0, actor="t", reason="t")
    assert rules.check_risk_reward(ctx, cfg) is None


def test_spread_checks_absolute_and_pct() -> None:
    now = datetime.now(UTC)
    base = risk_config.RiskConfiguration(
        version=1,
        created_at=now,
        updated_at=now,
        actor="t",
        change_reason="t",
        max_total_trading_capital=100_000.0,
        max_spread_pct=0.1,
        max_spread_abs=1.0,
    )
    ctx = make_context(spread_pct=0.5, spread_abs=0.01)
    violation = rules.check_spread(ctx, base)
    assert violation is not None
    assert violation.rule_id == "SPREAD_EXCEEDS_PCT_MAX"

    ctx2 = make_context(spread_pct=0.01, spread_abs=5.0)
    violation2 = rules.check_spread(ctx2, base)
    assert violation2 is not None
    assert violation2.rule_id == "SPREAD_EXCEEDS_ABSOLUTE_MAX"


def test_slippage_check() -> None:
    now = datetime.now(UTC)
    cfg = risk_config.RiskConfiguration(
        version=1,
        created_at=now,
        updated_at=now,
        actor="t",
        change_reason="t",
        max_total_trading_capital=100_000.0,
        max_slippage_pct=0.2,
    )
    ctx = make_context()
    ctx = ctx.model_copy(update={"expected_slippage_pct": 1.0})
    violation = rules.check_slippage(ctx, cfg)
    assert violation is not None
    assert violation.rule_id == "SLIPPAGE_EXCEEDS_MAX"


def test_volatility_check_warns_above_max() -> None:
    now = datetime.now(UTC)
    cfg = risk_config.RiskConfiguration(
        version=1,
        created_at=now,
        updated_at=now,
        actor="t",
        change_reason="t",
        max_total_trading_capital=100_000.0,
        max_volatility_atr_pct=2.0,
    )
    ctx = make_context(atr_pct=10.0)
    violation = rules.check_volatility(ctx, cfg)
    assert violation is not None
    assert violation.severity is RuleSeverity.WARNING


def test_liquidity_check_warns_below_minimum() -> None:
    now = datetime.now(UTC)
    cfg = risk_config.RiskConfiguration(
        version=1,
        created_at=now,
        updated_at=now,
        actor="t",
        change_reason="t",
        max_total_trading_capital=100_000.0,
        min_liquidity_volume=10_000.0,
    )
    ctx = make_context(recent_volume=1.0)
    violation = rules.check_liquidity(ctx, cfg)
    assert violation is not None
    assert violation.rule_id == "LIQUIDITY_BELOW_MINIMUM"


def test_evidence_based_multiplier_conflicted_rejects() -> None:
    cfg = risk_config.conservative(100_000.0, actor="t", reason="t")
    ctx = make_context(evidence_agreement_score=0.1)
    multiplier, violation = rules.evidence_based_multiplier(ctx, cfg)
    assert multiplier == 0.0
    assert violation is not None
    assert violation.rule_id == "EVIDENCE_AGREEMENT_TOO_LOW"


def test_evidence_based_multiplier_strong_gives_full_risk() -> None:
    cfg = risk_config.conservative(100_000.0, actor="t", reason="t")
    ctx = make_context(evidence_agreement_score=0.99)
    multiplier, violation = rules.evidence_based_multiplier(ctx, cfg)
    assert multiplier == 1.0
    assert violation is None


def test_evidence_based_multiplier_never_unlimited_even_at_max_confidence() -> None:
    # Confidence alone (via Signal.strength) is separate from evidence score;
    # this asserts the multiplier is capped at 1.0, never amplifying beyond it.
    cfg = risk_config.conservative(100_000.0, actor="t", reason="t")
    ctx = make_context(evidence_agreement_score=1.0)
    multiplier, _ = rules.evidence_based_multiplier(ctx, cfg)
    assert multiplier <= 1.0


def test_evidence_based_multiplier_absent_defaults_to_full() -> None:
    cfg = risk_config.conservative(100_000.0, actor="t", reason="t")
    ctx = make_context(evidence_agreement_score=None)
    multiplier, violation = rules.evidence_based_multiplier(ctx, cfg)
    assert multiplier == 1.0
    assert violation is None


def test_regime_multiplier_unknown_is_zero() -> None:
    cfg = risk_config.conservative(100_000.0, actor="t", reason="t")
    assert rules.regime_multiplier(MarketRegime.UNKNOWN.value, cfg) == 0.0
    assert rules.regime_multiplier(MarketRegime.TRENDING_UP.value, cfg) > 0.0
