"""End-to-end tests for `DecisionPipeline.evaluate()` — the real integration
point ROADMAP.md Phase 10 asks for: Strategy -> (Forecast) -> (AI Advisory)
-> Risk Engine -> Demo Execution, with every outcome persisted as an
`ExecutionEvent` audit record. Uses the real app (`MockExchangeProvider`,
in-memory sqlite) exactly like the other demo-trading integration tests —
no live network, no LLM cost (`MockLLMProvider` is the default)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select

from app.db.models import DemoAccount, User
from app.decision_pipeline.candle_adapter import closed_strategy_candles
from app.decision_pipeline.models import DecisionOutcome
from app.decision_pipeline.pipeline import DecisionPipeline
from app.domain.market import Candle as ExchangeCandle
from app.domain.market import CandleInterval
from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength
from app.risk.config import default_safe
from app.risk.pipeline import RiskEngine
from app.strategies.market_types import Timeframe
from tests.fixtures.sample_candles import trending_candles


def _to_exchange_candles(symbol: str, candles) -> list[ExchangeCandle]:
    out = []
    for c in candles:
        out.append(
            ExchangeCandle(
                exchange="mock",
                symbol=symbol,
                interval=CandleInterval.ONE_HOUR,
                open_time=c.open_time,
                close_time=c.close_time,
                open=Decimal(str(c.open)),
                high=Decimal(str(c.high)),
                low=Decimal(str(c.low)),
                close=Decimal(str(c.close)),
                volume=Decimal(str(c.volume)),
            )
        )
    return out


async def _setup_account(app, *, symbol: str) -> tuple[User, DemoAccount]:
    session_factory = app.state.session_factory
    async with session_factory() as session:
        user = (await session.execute(select(User))).scalars().first()
        account = (
            (await session.execute(select(DemoAccount).where(DemoAccount.user_id == user.id)))
            .scalars()
            .first()
        )
        return user, account


def _register_and_create_account(client) -> None:
    client.post(
        "/api/v1/auth/register",
        json={"email": "trader@example.com", "password": "correct-horse-battery"},
    )
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": "trader@example.com", "password": "correct-horse-battery"},
    )
    token = resp.json()["access_token"]
    client.headers.update({"Authorization": f"Bearer {token}"})
    client.post(
        "/api/v1/demo/accounts",
        json={
            "name": "Orchestrator Test Account",
            "base_currency": "USDT",
            "initial_capital": "1000000",
            "max_position_size_pct": "50",
            "max_open_positions": 5,
        },
    )


def _buy_signal_with_stop(
    *, market: str, timeframe: Timeframe, as_of, current_price: float
) -> Signal:
    """A directional signal shaped like what trend-following/momentum/
    breakout/mean-reversion actually produce (stop-loss + take-profit set) —
    hand-built rather than mined from a random-walk fixture, so the test
    exercises `DecisionPipeline`'s own wiring deterministically instead of
    depending on a specific reference strategy firing on synthetic data
    (see `tests/unit/test_strategies.py` — none of the 5 reference
    strategies' own tests assert an unconditional BUY except DCA, which
    deliberately carries no stop-loss and is exercised separately below)."""
    return Signal(
        timestamp=as_of,
        market=market,
        timeframe=timeframe,
        strategy_id="trend-following",
        strategy_version="v1",
        action=SignalAction.BUY,
        strength=SignalStrength(strength=0.8, model_confidence=0.8),
        regime=MarketRegime.TRENDING_UP,
        stop_loss=current_price * 0.95,
        take_profit=current_price * 1.20,  # rr=4.0, clear of the conservative profile's 2.0 min
        reason="hand-built deterministic fixture for pipeline wiring test",
        data_timestamp=as_of,
    )


@pytest.mark.asyncio
async def test_pipeline_executes_a_real_buy_end_to_end(demo_client):
    _register_and_create_account(demo_client)
    app = demo_client.app
    symbol = "BTC-USDT"

    candles = trending_candles(30, drift_pct=0.1, seed=2, market=symbol)
    exchange_candles = _to_exchange_candles(symbol, candles)
    strategy_candles = closed_strategy_candles(
        exchange_candles, as_of=exchange_candles[-1].close_time
    )
    as_of = strategy_candles[-1].close_time
    signal = _buy_signal_with_stop(
        market=symbol, timeframe=Timeframe.H1, as_of=as_of, current_price=strategy_candles[-1].close
    )

    user, account = await _setup_account(app, symbol=symbol)
    demo_service = app.state.demo_account_service
    risk_engine = RiskEngine(config=default_safe(1_000_000.0, actor="test"))
    pipeline = DecisionPipeline(demo_account_service=demo_service, risk_engine=risk_engine)

    async with app.state.session_factory() as session:
        decision = await pipeline.evaluate(
            session,
            user=user,
            account=account,
            market=symbol,
            timeframe=Timeframe.H1,
            strategy_id="trend-following",
            candles=strategy_candles,
            use_forecast=False,
            use_ai_advisory=False,
            signal_override=(signal, MarketRegime.TRENDING_UP),
        )

    assert decision.strategy_signal is not None
    assert decision.strategy_signal.action.value == "BUY"
    assert decision.outcome in (
        DecisionOutcome.RISK_APPROVED_EXECUTED,
        DecisionOutcome.RISK_REDUCED_EXECUTED,
    ), decision.reason
    assert decision.order_id is not None
    assert decision.filled_quantity is not None and decision.filled_quantity > 0
    assert decision.risk_decision is not None
    assert decision.risk_decision.status.value in ("APPROVED", "REDUCED")

    positions = demo_client.get(f"/api/v1/demo/accounts/{account.id}/positions").json()["positions"]
    assert len(positions) == 1
    assert positions[0]["symbol"] == symbol

    # Bracket exit orders (deterministic, non-LLM-dependent per the task's
    # stop-loss requirement) should have been placed alongside the entry.
    orders = demo_client.get(f"/api/v1/demo/accounts/{account.id}/orders").json()["orders"]
    order_types = {o["order_type"] for o in orders}
    assert "stop_loss" in order_types
    assert "take_profit" in order_types


@pytest.mark.asyncio
async def test_pipeline_rejects_dca_signal_missing_required_stop_loss(demo_client):
    """DCA's own signal never carries a stop-loss (it's a scheduled-entry
    strategy, not stop-managed) — the default, conservative `RiskConfiguration`
    requires one for every autonomous BUY, so this should be rejected rather
    than silently allowed through. Confirms the Risk Engine gate is genuinely
    in the loop, not bypassed for convenience."""
    _register_and_create_account(demo_client)
    app = demo_client.app
    symbol = "BTC-USDT"

    candles = trending_candles(30, drift_pct=0.1, seed=2, market=symbol)
    exchange_candles = _to_exchange_candles(symbol, candles)
    strategy_candles = closed_strategy_candles(
        exchange_candles, as_of=exchange_candles[-1].close_time
    )

    user, account = await _setup_account(app, symbol=symbol)
    demo_service = app.state.demo_account_service
    risk_engine = RiskEngine(config=default_safe(1_000_000.0, actor="test"))
    pipeline = DecisionPipeline(demo_account_service=demo_service, risk_engine=risk_engine)

    async with app.state.session_factory() as session:
        decision = await pipeline.evaluate(
            session,
            user=user,
            account=account,
            market=symbol,
            timeframe=Timeframe.H1,
            strategy_id="dca",
            candles=strategy_candles,
            use_forecast=False,
            use_ai_advisory=False,
        )

    assert decision.strategy_signal is not None
    assert decision.strategy_signal.action.value == "BUY"
    assert decision.strategy_signal.stop_loss is None
    assert decision.outcome == DecisionOutcome.RISK_REJECTED
    assert decision.order_id is None


@pytest.mark.asyncio
async def test_pipeline_records_hold_without_placing_an_order(demo_client):
    _register_and_create_account(demo_client)
    app = demo_client.app
    symbol = "BTC-USDT"

    # drift_pct=0 -> flat market -> every reference strategy should HOLD.
    candles = trending_candles(150, drift_pct=0.0, volume=1.0, seed=3, market=symbol)
    exchange_candles = _to_exchange_candles(symbol, candles)
    strategy_candles = closed_strategy_candles(
        exchange_candles, as_of=exchange_candles[-1].close_time
    )

    user, account = await _setup_account(app, symbol=symbol)
    demo_service = app.state.demo_account_service
    risk_engine = RiskEngine(config=default_safe(1_000_000.0, actor="test"))
    pipeline = DecisionPipeline(demo_account_service=demo_service, risk_engine=risk_engine)

    async with app.state.session_factory() as session:
        decision = await pipeline.evaluate(
            session,
            user=user,
            account=account,
            market=symbol,
            timeframe=Timeframe.H1,
            strategy_id="trend-following",
            candles=strategy_candles,
            use_forecast=False,
            use_ai_advisory=False,
        )

    assert decision.outcome == DecisionOutcome.NO_SIGNAL
    assert decision.order_id is None

    positions = demo_client.get(f"/api/v1/demo/accounts/{account.id}/positions").json()["positions"]
    assert positions == []


@pytest.mark.asyncio
async def test_pipeline_rejects_when_kill_switch_active(demo_client):
    _register_and_create_account(demo_client)
    app = demo_client.app
    symbol = "BTC-USDT"

    candles = trending_candles(30, drift_pct=0.1, seed=2, market=symbol)
    exchange_candles = _to_exchange_candles(symbol, candles)
    strategy_candles = closed_strategy_candles(
        exchange_candles, as_of=exchange_candles[-1].close_time
    )

    user, account = await _setup_account(app, symbol=symbol)
    demo_service = app.state.demo_account_service
    risk_engine = RiskEngine(config=default_safe(1_000_000.0, actor="test"))
    risk_engine.state.kill_switch.enable()
    pipeline = DecisionPipeline(demo_account_service=demo_service, risk_engine=risk_engine)

    async with app.state.session_factory() as session:
        decision = await pipeline.evaluate(
            session,
            user=user,
            account=account,
            market=symbol,
            timeframe=Timeframe.H1,
            strategy_id="dca",
            candles=strategy_candles,
            use_forecast=False,
            use_ai_advisory=False,
        )

    assert decision.outcome == DecisionOutcome.RISK_REJECTED
    assert decision.order_id is None

    positions = demo_client.get(f"/api/v1/demo/accounts/{account.id}/positions").json()["positions"]
    assert positions == []
