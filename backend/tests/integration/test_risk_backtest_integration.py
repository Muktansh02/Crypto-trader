"""Backtest Integration (RISK_ENGINE.md/task 'Backtest Integration'):
proves every non-HOLD `Signal` produced by a Strategy Engine backtest run
can be fed through the Risk Engine's real gate and produces a valid,
auditable `RiskDecision` -- the same code path Demo/Forward-Test trading
would use.

Scope note: this composes the *existing* backtest runner
(`app/strategies/backtest.py`, scope-limited per docs/strategy-engine.md
Sec 12) with the Risk Engine rather than rewriting the runner to call
`RiskEngine.evaluate()` at every simulated bar -- that deeper wiring belongs
to the real Phase 7 Backtesting Engine (which absorbs/replaces this runner
per its own scope note) and to Phase 6 Execution once they exist. What's
proven here: the two systems compose correctly today, with no format/model
mismatch, and the Risk Engine treats backtest-sourced signals identically to
any other source.
"""

from __future__ import annotations

from datetime import timedelta

from app.domain.position import PositionSide, PositionState
from app.domain.signal import SignalAction
from app.risk import config as risk_config
from app.risk.context import RiskDecisionContext
from app.risk.pipeline import RiskEngine
from app.strategies.backtest import BacktestConfig, run_backtest
from app.strategies.base import build_config
from app.strategies.breakout import BreakoutStrategy
from tests.fixtures.sample_candles import breakout_candles


def test_every_backtest_buy_sell_signal_can_be_risk_gated() -> None:
    candles = breakout_candles(80, seed=4)
    config = build_config(
        BreakoutStrategy.parameter_specs(),
        strategy_id=BreakoutStrategy.STRATEGY_ID,
        strategy_version="v1",
    )
    strategy = BreakoutStrategy(config)
    result = run_backtest(
        strategy,
        candles,
        market=candles[0].market,
        timeframe=candles[0].timeframe,
        config=BacktestConfig(),
    )

    tradeable_signals = [
        s for s in result.signals if s.action in (SignalAction.BUY, SignalAction.SELL)
    ]
    assert tradeable_signals, "fixture should produce at least one tradeable signal"

    engine = RiskEngine(
        config=risk_config.balanced(100_000.0, actor="test", reason="backtest integration")
    )
    position = PositionState(market=candles[0].market)

    decisions = []
    for signal in tradeable_signals:
        ctx = RiskDecisionContext(
            as_of=signal.timestamp + timedelta(seconds=1),
            strategy_id=signal.strategy_id,
            signal=signal,
            position=position,
            current_price=signal.entry_zone[0] if signal.entry_zone else 100.0,
            recent_volume=1_000_000.0,
            spread_pct=0.05,
            atr=1.5,
            atr_pct=1.5,
            market_data_timestamp=signal.data_timestamp,
            portfolio_state_timestamp=signal.timestamp,
        )
        decision = engine.evaluate(ctx)
        decisions.append(decision)
        # Track position so a later SELL is treated as an exit, not a short.
        if decision.is_tradeable and signal.action is SignalAction.BUY:
            position = PositionState(
                market=candles[0].market,
                side=PositionSide.LONG,
                quantity=decision.approved_quantity,
                average_entry_price=ctx.current_price,
            )
        elif signal.action is SignalAction.SELL and not position.is_flat:
            position = PositionState(market=candles[0].market)

    assert len(decisions) == len(tradeable_signals)
    for decision in decisions:
        assert decision.approved_quantity <= decision.requested_quantity
        assert decision.approved_capital <= decision.requested_capital
        assert decision.configuration_version == engine.config.version
