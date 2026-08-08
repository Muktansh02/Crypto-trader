"""Integration tests for the full Risk Engine pipeline
(`app/risk/pipeline.py::RiskEngine.evaluate`) -- one rule/branch per test,
per TESTING.md's "risk/ ... must cover every rule/branch, including veto and
downsize paths" requirement.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.domain.position import PositionSide
from app.domain.risk import CircuitBreakerType, RiskStatus
from app.domain.signal import MarketRegime, SignalAction
from app.risk import config as risk_config
from app.risk.pipeline import RiskEngine
from tests.fixtures.risk_helpers import EPOCH, make_context, make_position, make_signal


def _engine(**overrides: object) -> RiskEngine:
    cfg = risk_config.balanced(100_000.0, actor="test", reason="test-setup")
    if overrides:
        cfg = cfg.revise(actor="test", reason="test-override", **overrides)
    return RiskEngine(config=cfg)


def test_hold_signal_is_a_zero_impact_passthrough() -> None:
    engine = _engine()
    signal = make_signal(action=SignalAction.HOLD)
    ctx = make_context(signal=signal)
    decision = engine.evaluate(ctx)
    assert decision.status is RiskStatus.APPROVED
    assert decision.approved_quantity == 0.0
    assert decision.approved_capital == 0.0


def test_exit_signal_is_approved_at_full_position_quantity() -> None:
    engine = _engine()
    signal = make_signal(action=SignalAction.CLOSE)
    position = make_position(side=PositionSide.LONG, quantity=5.0)
    ctx = make_context(signal=signal, position=position)
    decision = engine.evaluate(ctx)
    assert decision.status is RiskStatus.APPROVED
    assert decision.approved_quantity == 5.0
    assert decision.approved_capital == 0.0  # exits don't reserve new capital


def test_buy_is_approved_within_limits_and_reserves_capital() -> None:
    engine = _engine()
    ctx = make_context()
    decision = engine.evaluate(ctx)
    assert decision.status in (RiskStatus.APPROVED, RiskStatus.REDUCED)
    assert decision.approved_quantity > 0
    assert decision.approved_capital > 0
    assert decision.approved_quantity <= decision.requested_quantity
    assert decision.approved_capital <= decision.requested_capital
    assert engine.state.capital.reserved() == pytest.approx(decision.approved_capital)


def test_buy_never_approves_more_than_requested_capital() -> None:
    engine = _engine()
    ctx = make_context(requested_capital=200_000.0)  # far above any cap
    decision = engine.evaluate(ctx)
    assert decision.approved_capital <= engine.config.max_per_trade_capital + 1e-6


def test_buy_rejected_when_no_stop_loss_and_required() -> None:
    engine = _engine()
    signal = make_signal(action=SignalAction.BUY, stop_loss=None, take_profit=None)
    ctx = make_context(signal=signal)
    decision = engine.evaluate(ctx)
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "STOP_LOSS_REQUIRED" for r in decision.triggered_rules)
    assert decision.approved_quantity == 0
    assert decision.approved_capital == 0


def test_sell_while_flat_is_rejected_as_a_short() -> None:
    engine = _engine()
    signal = make_signal(action=SignalAction.SELL)
    ctx = make_context(signal=signal, position=make_position())
    decision = engine.evaluate(ctx)
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "SHORT_NOT_SUPPORTED" for r in decision.triggered_rules)


def test_data_quality_gate_rejects_stale_market_data() -> None:
    engine = _engine()
    ctx = make_context(market_data_timestamp=EPOCH - timedelta(hours=2))
    decision = engine.evaluate(ctx)
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "DATA_STALE_MARKET" for r in decision.triggered_rules)


def test_kill_switch_blocks_new_entries_but_not_exits() -> None:
    engine = _engine()
    engine.enable_kill_switch()

    buy_ctx = make_context()
    buy_decision = engine.evaluate(buy_ctx)
    assert buy_decision.status is RiskStatus.REJECTED

    exit_signal = make_signal(action=SignalAction.CLOSE)
    exit_ctx = make_context(
        signal=exit_signal, position=make_position(side=PositionSide.LONG, quantity=1.0)
    )
    exit_decision = engine.evaluate(exit_ctx)
    assert exit_decision.status is RiskStatus.APPROVED


def test_emergency_stop_blocks_new_entries_but_not_exits() -> None:
    engine = _engine()
    engine.activate_emergency_stop(actor="admin", reason="incident", at=EPOCH)

    buy_decision = engine.evaluate(make_context())
    assert buy_decision.status is RiskStatus.REJECTED

    exit_signal = make_signal(action=SignalAction.CLOSE)
    exit_ctx = make_context(
        signal=exit_signal, position=make_position(side=PositionSide.LONG, quantity=1.0)
    )
    assert engine.evaluate(exit_ctx).status is RiskStatus.APPROVED

    engine.deactivate_emergency_stop(actor="admin", reason="resolved", at=EPOCH)
    assert engine.evaluate(
        make_context(
            as_of=EPOCH + timedelta(minutes=5),
            market_data_timestamp=EPOCH + timedelta(minutes=5),
            portfolio_state_timestamp=EPOCH + timedelta(minutes=5),
        )
    ).status in (
        RiskStatus.APPROVED,
        RiskStatus.REDUCED,
    )


def test_drawdown_halt_blocks_new_entries_until_manual_reset() -> None:
    engine = _engine(max_drawdown_pct=0.10)
    engine.update_equity(100_000.0, at=EPOCH)
    engine.update_equity(89_000.0, at=EPOCH)  # 11% drawdown > 10%
    assert engine.state.drawdown.halted is True

    decision = engine.evaluate(make_context())
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "DRAWDOWN_HALT_ACTIVE" for r in decision.triggered_rules)

    engine.reset_drawdown_halt(actor="admin", reason="reviewed")
    assert engine.state.drawdown.halted is False


def test_daily_loss_limit_blocks_new_entries() -> None:
    engine = _engine(max_daily_loss=2000.0)
    engine.record_exit(
        market="BTC/USDT", strategy_id="s1", exit_notional=0.0, realized_pnl=-2001.0, at=EPOCH
    )
    decision = engine.evaluate(make_context())
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "DAILY_LOSS_LIMIT_REACHED" for r in decision.triggered_rules)


def test_weekly_loss_limit_blocks_new_entries() -> None:
    engine = _engine(max_weekly_loss=3000.0, max_daily_loss=20_000.0)
    engine.record_exit(
        market="BTC/USDT", strategy_id="s1", exit_notional=0.0, realized_pnl=-3001.0, at=EPOCH
    )
    decision = engine.evaluate(make_context())
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "WEEKLY_LOSS_LIMIT_REACHED" for r in decision.triggered_rules)


def test_portfolio_exposure_cap_rejects_once_reached() -> None:
    """Exposure state is seeded directly rather than relying on a prior
    evaluate() call to land exactly on the cap -- the safest-size-wins
    sizing engine (confidence/volatility/liquidity adjustments compounding
    with the risk-per-trade cap) makes the exact approved amount from a real
    evaluation intentionally conservative and not a fixed number; this test
    isolates the exposure-cap rule itself."""
    engine = _engine(max_portfolio_exposure_pct=0.05)  # cap = 5_000
    with engine.state.lock:
        engine.state.positions.add_exposure(
            market="ETH/USDT", strategy_id="other-strategy", amount=5_000.0
        )

    decision = engine.evaluate(make_context())
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "PORTFOLIO_EXPOSURE_LIMIT_REACHED" for r in decision.triggered_rules)


def test_single_asset_exposure_cap() -> None:
    engine = _engine(
        max_single_asset_exposure_pct=0.02, max_portfolio_exposure_pct=0.9
    )  # asset cap = 2_000
    with engine.state.lock:
        engine.state.positions.add_exposure(
            market="BTC/USDT", strategy_id="other-strategy", amount=2_000.0
        )

    decision = engine.evaluate(make_context())
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "SINGLE_ASSET_EXPOSURE_LIMIT_REACHED" for r in decision.triggered_rules)


def test_max_open_positions_limit() -> None:
    engine = _engine(
        max_open_positions=1,
        max_positions_per_asset=5,
        max_portfolio_exposure_pct=0.9,
        max_single_asset_exposure_pct=0.6,
    )
    first = engine.evaluate(make_context())
    assert first.status in (RiskStatus.APPROVED, RiskStatus.REDUCED)

    second_ctx = make_context(
        as_of=EPOCH + timedelta(seconds=120),
        market_data_timestamp=EPOCH + timedelta(seconds=120),
        portfolio_state_timestamp=EPOCH + timedelta(seconds=120),
        signal=make_signal(
            timestamp=EPOCH + timedelta(seconds=120),
            data_timestamp=EPOCH + timedelta(seconds=120),
            market="ETH/USDT",
        ),
    )
    second = engine.evaluate(second_ctx)
    assert second.status is RiskStatus.REJECTED
    assert any(r.rule_id == "MAX_OPEN_POSITIONS_REACHED" for r in second.triggered_rules)


def test_spread_exceeding_max_rejects() -> None:
    engine = _engine(max_spread_pct=0.01)
    ctx = make_context(spread_pct=1.0)
    decision = engine.evaluate(ctx)
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "SPREAD_EXCEEDS_PCT_MAX" for r in decision.triggered_rules)


def test_regime_unknown_rejects() -> None:
    engine = _engine()
    signal = make_signal(regime=MarketRegime.UNKNOWN)
    ctx = make_context(signal=signal)
    decision = engine.evaluate(ctx)
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "REGIME_RISK_MULTIPLIER_ZERO" for r in decision.triggered_rules)


def test_evidence_agreement_conflicted_rejects() -> None:
    engine = _engine()
    ctx = make_context(evidence_agreement_score=0.05)
    decision = engine.evaluate(ctx)
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "EVIDENCE_AGREEMENT_TOO_LOW" for r in decision.triggered_rules)


def test_circuit_breaker_tripped_blocks_new_entries() -> None:
    engine = _engine()
    engine.trip_circuit_breaker(
        CircuitBreakerType.ABNORMAL_VOLATILITY, reason="test trip", at=EPOCH
    )
    decision = engine.evaluate(make_context())
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id.startswith("CIRCUIT_BREAKER_") for r in decision.triggered_rules)


def test_loss_streak_pauses_strategy() -> None:
    engine = _engine(max_consecutive_losses=2)
    engine.record_exit(
        market="BTC/USDT",
        strategy_id="trend-following",
        exit_notional=0.0,
        realized_pnl=-10.0,
        at=EPOCH,
    )
    engine.record_exit(
        market="BTC/USDT",
        strategy_id="trend-following",
        exit_notional=0.0,
        realized_pnl=-10.0,
        at=EPOCH,
    )
    assert engine.state.loss_streaks.is_paused("trend-following") is True

    decision = engine.evaluate(make_context())
    assert decision.status is RiskStatus.REJECTED
    assert any(r.rule_id == "STRATEGY_PAUSED_LOSS_STREAK" for r in decision.triggered_rules)


def test_repeated_strategy_loss_breaker_does_not_block_unrelated_strategies() -> None:
    """REPEATED_STRATEGY_LOSS is recorded per-strategy (`is_paused`), not as
    a global halt -- a different strategy must still be able to trade."""
    engine = _engine(max_consecutive_losses=2)
    engine.record_exit(
        market="BTC/USDT",
        strategy_id="trend-following",
        exit_notional=0.0,
        realized_pnl=-10.0,
        at=EPOCH,
    )
    engine.record_exit(
        market="BTC/USDT",
        strategy_id="trend-following",
        exit_notional=0.0,
        realized_pnl=-10.0,
        at=EPOCH,
    )
    assert engine.state.loss_streaks.is_paused("trend-following") is True

    # Different market too, so the (market-scoped) post-exit cooldown from
    # the trend-following losses above doesn't confound this assertion.
    other_signal = make_signal(strategy_id="momentum", market="ETH/USDT")
    decision = engine.evaluate(make_context(signal=other_signal, strategy_id="momentum"))
    assert decision.status in (RiskStatus.APPROVED, RiskStatus.REDUCED)


def test_duplicate_signal_rejected() -> None:
    engine = _engine(max_positions_per_asset=5, max_open_positions=5)
    ctx = make_context()
    first = engine.evaluate(ctx)
    assert first.status in (RiskStatus.APPROVED, RiskStatus.REDUCED)

    # Same signal fingerprint (same strategy/market/action/minute bucket).
    dup_ctx = make_context(
        as_of=EPOCH + timedelta(seconds=5),
        market_data_timestamp=EPOCH + timedelta(seconds=5),
        portfolio_state_timestamp=EPOCH + timedelta(seconds=5),
    )
    second = engine.evaluate(dup_ctx)
    assert second.status is RiskStatus.REJECTED
    assert any(r.rule_id == "DUPLICATE_SIGNAL" for r in second.triggered_rules)


def test_min_order_interval_enforced() -> None:
    engine = _engine(min_seconds_between_orders=60.0, duplicate_window_seconds=0.0)
    first = engine.evaluate(make_context())
    assert first.status in (RiskStatus.APPROVED, RiskStatus.REDUCED)

    soon_ctx = make_context(
        as_of=EPOCH + timedelta(seconds=5),
        market_data_timestamp=EPOCH + timedelta(seconds=5),
        portfolio_state_timestamp=EPOCH + timedelta(seconds=5),
        signal=make_signal(
            timestamp=EPOCH + timedelta(seconds=5),
            data_timestamp=EPOCH + timedelta(seconds=5),
            market="ETH/USDT",
        ),
    )
    second = engine.evaluate(soon_ctx)
    assert second.status is RiskStatus.REJECTED
    assert any(r.rule_id == "MIN_ORDER_INTERVAL_NOT_MET" for r in second.triggered_rules)


def test_cooldown_after_entry_blocks_reentry_same_market() -> None:
    engine = _engine(
        cooldown_seconds_after_entry=3600.0,
        min_seconds_between_orders=0.0,
        duplicate_window_seconds=0.0,
        max_positions_per_asset=5,
        max_open_positions=5,
    )
    first = engine.evaluate(make_context())
    assert first.status in (RiskStatus.APPROVED, RiskStatus.REDUCED)

    soon_ctx = make_context(
        as_of=EPOCH + timedelta(seconds=30),
        market_data_timestamp=EPOCH + timedelta(seconds=30),
        portfolio_state_timestamp=EPOCH + timedelta(seconds=30),
        signal=make_signal(
            timestamp=EPOCH + timedelta(seconds=30), data_timestamp=EPOCH + timedelta(seconds=30)
        ),
    )
    second = engine.evaluate(soon_ctx)
    assert second.status is RiskStatus.REJECTED
    assert any(r.rule_id == "COOLDOWN_AFTER_ENTRY" for r in second.triggered_rules)


def test_record_exit_releases_capital_and_exposure() -> None:
    engine = _engine()
    decision = engine.evaluate(make_context())
    assert decision.status in (RiskStatus.APPROVED, RiskStatus.REDUCED)
    reservation_id = decision.metadata["reservation_id"]
    assert engine.state.capital.reserved() > 0
    assert engine.state.positions.gross_exposure > 0

    engine.record_exit(
        market="BTC/USDT",
        strategy_id="trend-following",
        exit_notional=decision.approved_capital,
        realized_pnl=50.0,
        at=EPOCH + timedelta(minutes=10),
        reservation_id=reservation_id,
    )
    assert engine.state.capital.reserved() == pytest.approx(0.0)
    assert engine.state.positions.gross_exposure == pytest.approx(0.0)


def test_configuration_version_recorded_on_decision() -> None:
    engine = _engine()
    decision = engine.evaluate(make_context())
    assert decision.configuration_version == engine.config.version


def test_update_config_requires_higher_version() -> None:
    engine = _engine()
    with pytest.raises(ValueError):
        engine.update_config(engine.config, actor="admin", reason="noop")
