"""`TradingOrchestrator` lifecycle + one real decision cycle, against the
real app (`MockExchangeProvider`, in-memory sqlite, `MockLLMProvider`) —
no live network, no LLM cost."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.db.models import DemoAccount, User
from app.orchestrator.config import BotConfig, MarketConfig
from app.orchestrator.market_poller import MarketPoller
from app.orchestrator.state import BotState
from app.orchestrator.trading_orchestrator import TradingOrchestrator
from app.risk.config import default_safe
from app.risk.pipeline import RiskEngine
from app.strategies.market_types import Timeframe


async def _setup(app) -> tuple[User, DemoAccount]:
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


async def _build_orchestrator(demo_client) -> TradingOrchestrator:
    _register_and_create_account(demo_client)
    app = demo_client.app
    user, account = await _setup(app)

    config = BotConfig(
        name="Test Bot",
        demo_account_id=account.id,
        markets=(MarketConfig(market="BTC-USDT", timeframes=(Timeframe.H1,)),),
        strategy_ids=("trend-following",),
        poll_interval_seconds=5.0,
        position_monitor_interval_seconds=5.0,
        reconciliation_interval_seconds=30.0,
        use_forecast=False,
        use_ai_advisory=False,
    )
    risk_engine = RiskEngine(config=default_safe(1_000_000.0, actor="test"))
    return TradingOrchestrator(
        config=config,
        settings=app.state.settings,
        session_factory=app.state.session_factory,
        demo_account_service=app.state.demo_account_service,
        risk_engine=risk_engine,
        market_client=app.state.market_client,
        owner=user,
    )


@pytest.mark.asyncio
async def test_start_stop_lifecycle(demo_client):
    orchestrator = await _build_orchestrator(demo_client)
    assert orchestrator.health.state == BotState.STOPPED

    await orchestrator.start()
    assert orchestrator.health.state == BotState.RUNNING
    assert orchestrator.health.started_at is not None
    assert len(orchestrator._tasks) > 0

    await orchestrator.stop()
    assert orchestrator.health.state == BotState.STOPPED
    assert orchestrator._tasks == []


@pytest.mark.asyncio
async def test_pause_and_resume(demo_client):
    orchestrator = await _build_orchestrator(demo_client)
    await orchestrator.start()

    await orchestrator.pause()
    assert orchestrator.health.state == BotState.PAUSED
    assert orchestrator._trading_paused is True

    await orchestrator.resume()
    assert orchestrator.health.state == BotState.RUNNING
    assert orchestrator._trading_paused is False

    await orchestrator.stop()


@pytest.mark.asyncio
async def test_cannot_start_twice(demo_client):
    orchestrator = await _build_orchestrator(demo_client)
    await orchestrator.start()
    with pytest.raises(RuntimeError):
        await orchestrator.start()
    await orchestrator.stop()


@pytest.mark.asyncio
async def test_emergency_stop_activates_real_risk_engine_and_requires_explicit_reset(demo_client):
    orchestrator = await _build_orchestrator(demo_client)
    await orchestrator.start()

    await orchestrator.emergency_stop(actor="test-user", reason="manual test halt")
    assert orchestrator.health.state == BotState.HALTED
    assert orchestrator._risk_engine.state.emergency_stop.active is True
    assert orchestrator._trading_paused is True

    # Starting again must not be possible until the halt is explicitly reset.
    with pytest.raises(RuntimeError):
        await orchestrator.pause()

    await orchestrator.reset_emergency_stop(actor="test-user", reason="test resolved")
    assert orchestrator._risk_engine.state.emergency_stop.active is False
    assert orchestrator.health.state == BotState.STOPPED


def _standalone_poller(orchestrator: TradingOrchestrator) -> MarketPoller:
    """A poller instance the orchestrator's own background tasks never
    touch — calling `_on_new_candles` directly (as these tests do, to avoid
    depending on real wall-clock poll timing) alongside a *started*
    orchestrator would otherwise race against its live `run_forever()`
    background pollers for the same shared instance."""
    return MarketPoller(
        market_client=orchestrator._market_client,
        market="BTC-USDT",
        timeframe=Timeframe.H1,
        poll_interval_seconds=5.0,
    )


@pytest.mark.asyncio
async def test_paused_orchestrator_skips_new_decisions(demo_client):
    orchestrator = await _build_orchestrator(demo_client)
    orchestrator.health.state = BotState.RUNNING
    orchestrator._trading_paused = True

    candles = await _standalone_poller(orchestrator).poll_once()
    await orchestrator._on_new_candles("BTC-USDT", Timeframe.H1, candles)
    assert orchestrator.health.decisions_evaluated == 0


@pytest.mark.asyncio
async def test_running_orchestrator_evaluates_a_decision_and_updates_health(demo_client):
    orchestrator = await _build_orchestrator(demo_client)
    orchestrator.health.state = BotState.RUNNING

    candles = await _standalone_poller(orchestrator).poll_once()
    assert candles, "MockExchangeProvider should have produced closed candles"

    await orchestrator._on_new_candles("BTC-USDT", Timeframe.H1, candles)
    assert orchestrator.health.decisions_evaluated == 1
    assert orchestrator.health.last_strategy_evaluation_at is not None


@pytest.mark.asyncio
async def test_position_monitor_and_reconciliation_run_without_error(demo_client):
    orchestrator = await _build_orchestrator(demo_client)
    await orchestrator._monitor_positions_once()
    await orchestrator._reconcile_once()
    assert orchestrator.health.reconciliation_ok is True
    assert orchestrator.health.last_reconciliation_at is not None
