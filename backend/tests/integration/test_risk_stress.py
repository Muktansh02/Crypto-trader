"""STRESS TEST (task section 'Stress Test'): a large number of signals
across multiple markets/strategies, conflicting BUY/SELL sequences, rapid
succession, a mid-stream circuit-breaker activation, and deliberately
insufficient capital -- verifying no hard limit is ever violated.
"""

from __future__ import annotations

import random
from datetime import timedelta

from app.domain.position import PositionSide, PositionState, flat_position
from app.domain.risk import CircuitBreakerType, RiskStatus
from app.domain.signal import SignalAction
from app.risk import config as risk_config
from app.risk.pipeline import RiskEngine
from tests.fixtures.risk_helpers import EPOCH, make_context, make_signal


def test_large_signal_volume_across_many_markets_and_strategies_never_violates_hard_limits() -> (
    None
):
    total_capital = 50_000.0
    cfg = risk_config.balanced(total_capital, actor="test", reason="stress test").revise(
        actor="test",
        reason="stress test isolation",
        max_open_positions=8,
        max_positions_per_asset=1,
        max_portfolio_exposure_pct=0.9,
        max_single_asset_exposure_pct=0.6,
        min_seconds_between_orders=0.0,
        duplicate_window_seconds=0.0,
        cooldown_seconds_after_entry=0.0,
        cooldown_seconds_after_exit=0.0,
    )
    engine = RiskEngine(config=cfg)
    rng = random.Random(1234)
    markets = [f"ASSET{i}/USDT" for i in range(10)]
    strategies = ["trend-following", "momentum", "mean-reversion"]

    approved_count = 0
    rejected_count = 0
    reduced_count = 0

    for i in range(500):
        market = rng.choice(markets)
        strategy_id = rng.choice(strategies)
        action = rng.choice(["BUY", "SELL"])
        as_of = EPOCH + timedelta(seconds=i * 2)

        if i == 250:
            # Mid-stream circuit breaker activation -- must immediately
            # block all subsequent new entries.
            engine.trip_circuit_breaker(
                CircuitBreakerType.ABNORMAL_VOLATILITY, reason="stress test trip", at=as_of
            )

        signal = make_signal(
            market=market,
            strategy_id=strategy_id,
            action=SignalAction.BUY if action == "BUY" else SignalAction.SELL,
            stop_loss=95.0,
            take_profit=110.0,
            timestamp=as_of,
            data_timestamp=as_of,
        )
        # SELL signals target a synthetic open position so they're valid
        # exits, not attempted shorts.
        position = (
            flat_position(market)
            if action == "BUY"
            else PositionState(
                market=market, side=PositionSide.LONG, quantity=1.0, average_entry_price=100.0
            )
        )
        ctx = make_context(
            signal=signal,
            position=position,
            strategy_id=strategy_id,
            as_of=as_of,
            market_data_timestamp=as_of,
            portfolio_state_timestamp=as_of,
        )
        decision = engine.evaluate(ctx)

        # Hard invariants that must never be violated, regardless of load:
        assert decision.approved_quantity <= decision.requested_quantity + 1e-6
        assert decision.approved_capital <= decision.requested_capital + 1e-6
        assert engine.state.capital.reserved() <= total_capital + 1e-6

        if i >= 250 and action == "BUY":
            # After the trip, no new BUY may be approved.
            assert decision.status is RiskStatus.REJECTED

        if decision.status is RiskStatus.APPROVED:
            approved_count += 1
        elif decision.status is RiskStatus.REDUCED:
            reduced_count += 1
        else:
            rejected_count += 1

    assert approved_count + reduced_count + rejected_count == 500
    # The system should have rejected a meaningful share of the flood
    # (position limits, exposure caps, the mid-stream breaker) -- it must
    # not have waved everything through.
    assert rejected_count > 0
    assert engine.state.capital.reserved() <= total_capital + 1e-6
