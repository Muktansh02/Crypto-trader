"""Integration tests for Forward Testing / Paper Trading (`ROADMAP.md`
Phase 11) — session lifecycle, real decision persistence, accounting,
reconciliation, drift, recovery, and readiness evidence. Uses the real app
(`MockExchangeProvider`, in-memory sqlite, `MockLLMProvider`) exactly like
the Decision Pipeline / Orchestrator integration tests — no live network,
no LLM cost."""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.db import demo_repository as demo_repo
from app.db import forward_test_repository as ft_repo
from app.db.models import User
from app.decision_pipeline.candle_adapter import closed_strategy_candles
from app.decision_pipeline.models import DecisionOutcome
from app.domain.market import Candle as ExchangeCandle
from app.domain.market import CandleInterval
from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength
from app.forward_testing.factory import build_runner
from app.forward_testing.models import (
    ForwardTestOutcome,
    ForwardTestSessionConfig,
    ForwardTestSessionStatus,
    InvalidSessionTransition,
    MarketDataFreshnessConfig,
    ReconciliationStatus,
    can_transition,
)
from app.forward_testing.reconciliation import reconcile_session
from app.forward_testing.recovery import recover_sessions
from app.forward_testing.session_service import create_session
from app.readiness.engine import ReadinessEngine
from app.readiness.models import GateStatus
from app.strategies.market_types import Timeframe
from tests.fixtures.sample_candles import trending_candles


def _to_exchange_candles(symbol: str, candles) -> list[ExchangeCandle]:
    return [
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
        for c in candles
    ]


def _register(client) -> None:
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


async def _get_user(app) -> User:
    async with app.state.session_factory() as session:
        return (await session.execute(select(User))).scalars().first()


def _buy_signal_with_stop(
    *, market: str, timeframe: Timeframe, as_of, current_price: float
) -> Signal:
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
        take_profit=current_price * 1.20,
        reason="deterministic fixture for forward-testing integration",
        data_timestamp=as_of,
    )


def _default_config(**overrides) -> ForwardTestSessionConfig:
    base = dict(
        name="Test Forward Test Session",
        starting_capital=1_000_000.0,
        markets=("BTC-USDT",),
        timeframes=(Timeframe.H1,),
        strategy_ids=("trend-following",),
        use_forecast=False,
        use_ai_advisory=False,
        risk_profile="conservative",
    )
    base.update(overrides)
    return ForwardTestSessionConfig(**base)


async def _build_started_runner(demo_client, *, config: ForwardTestSessionConfig | None = None):
    _register(demo_client)
    app = demo_client.app
    user = await _get_user(app)
    config = config or _default_config()

    async with app.state.session_factory() as session:
        row = await create_session(
            session, user=user, config=config, demo_account_service=app.state.demo_account_service
        )
    runner = build_runner(
        app, session_id=row.id, config=config, owner=user, demo_account_id=row.demo_account_id
    )
    return app, user, row, runner


# --- Safety ------------------------------------------------------------


def test_config_rejects_live_mode():
    with pytest.raises(ValidationError):
        ForwardTestSessionConfig(
            mode="live",  # type: ignore[arg-type]
            name="x",
            markets=("BTC-USDT",),
            strategy_ids=("trend-following",),
        )


def test_config_defaults_to_demo_mode():
    config = _default_config()
    assert config.mode == "demo"


def test_session_state_machine_rejects_invalid_transitions():
    assert can_transition(ForwardTestSessionStatus.CREATED, ForwardTestSessionStatus.RUNNING)
    assert not can_transition(ForwardTestSessionStatus.STOPPED, ForwardTestSessionStatus.RUNNING)
    with pytest.raises(InvalidSessionTransition):
        from app.forward_testing.models import transition

        transition(ForwardTestSessionStatus.STOPPED, ForwardTestSessionStatus.RUNNING)


# --- Lifecycle -----------------------------------------------------------


@pytest.mark.asyncio
async def test_create_start_pause_resume_stop_lifecycle(demo_client):
    # Deliberately unknown market (see test_recovery_reattaches_...'s note)
    # so the real background MarketPoller this test's start()/stop() spawns
    # never triggers a real (heavier) decision-evaluation/order-placement
    # DB write path — this test only exercises state-machine transitions.
    config = _default_config(markets=("ZZZZ-UNKNOWN",))
    app, user, row, runner = await _build_started_runner(demo_client, config=config)
    assert runner.status is ForwardTestSessionStatus.CREATED

    await runner.start()
    assert runner.status is ForwardTestSessionStatus.RUNNING
    assert runner.health.started_at is not None
    assert len(runner._tasks) > 0

    await runner.pause()
    assert runner.status is ForwardTestSessionStatus.PAUSED

    await runner.resume()
    assert runner.status is ForwardTestSessionStatus.RUNNING

    await runner.stop(reason="test complete")
    assert runner.status is ForwardTestSessionStatus.STOPPED
    assert runner._tasks == []

    async with app.state.session_factory() as session:
        persisted = await ft_repo.get_session(session, row.id)
        assert persisted.status == "STOPPED"
        assert persisted.stop_reason == "test complete"
        assert persisted.config_snapshot  # immutable snapshot was recorded
        assert persisted.start_time is not None
        assert persisted.end_time is not None


@pytest.mark.asyncio
async def test_starting_twice_raises(demo_client):
    config = _default_config(markets=("ZZZZ-UNKNOWN",))
    _app, _user, _row, runner = await _build_started_runner(demo_client, config=config)
    await runner.start()
    with pytest.raises(RuntimeError):
        await runner.start()
    await runner.stop()


@pytest.mark.asyncio
async def test_paused_session_produces_no_new_decisions(demo_client):
    """Mirrors `test_trading_orchestrator.py::test_paused_orchestrator_skips_new_decisions`
    — sets status directly rather than calling `start()`, so this doesn't
    race against real background `MarketPoller` loops polling
    `MockExchangeProvider`'s own real-time synthetic candles."""
    app, user, row, runner = await _build_started_runner(demo_client)
    runner.health.status = ForwardTestSessionStatus.RUNNING
    runner.health.status = ForwardTestSessionStatus.PAUSED

    candles = trending_candles(30, drift_pct=0.1, seed=2, market="BTC-USDT")
    exchange_candles = _to_exchange_candles("BTC-USDT", candles)
    as_of = exchange_candles[-1].close_time
    strategy_candles = closed_strategy_candles(exchange_candles, as_of=as_of)

    await runner._on_new_candles("BTC-USDT", Timeframe.H1, strategy_candles)
    assert runner.health.decisions_evaluated == 0


# --- Decision persistence / non-trade outcomes ----------------------------


@pytest.mark.asyncio
async def test_stale_market_data_recorded_as_no_new_trade(demo_client):
    config = _default_config(
        market_data_freshness=MarketDataFreshnessConfig(max_staleness_seconds=1.0)
    )
    app, user, row, runner = await _build_started_runner(demo_client, config=config)
    # No real loops attached (see note on test_paused_session_produces_no_new_decisions).
    runner.health.status = ForwardTestSessionStatus.RUNNING

    candles = trending_candles(30, drift_pct=0.1, seed=2, market="BTC-USDT")
    exchange_candles = _to_exchange_candles("BTC-USDT", candles)
    # These candles close long before "now" (fixture epoch is 2026-01-01) —
    # guaranteed stale against a 1-second freshness threshold.
    as_of = exchange_candles[-1].close_time
    strategy_candles = closed_strategy_candles(exchange_candles, as_of=as_of)

    await runner._evaluate_one("BTC-USDT", Timeframe.H1, strategy_candles, "trend-following")

    async with app.state.session_factory() as session:
        decisions = await ft_repo.list_decisions(session, session_id=row.id)
    assert len(decisions) == 1
    assert decisions[0].outcome == ForwardTestOutcome.STALE_MARKET_DATA.value


@pytest.mark.asyncio
async def test_no_trade_outcome_persisted_for_flat_market(demo_client):
    config = _default_config(
        market_data_freshness=MarketDataFreshnessConfig(max_staleness_seconds=10**12)
    )
    app, user, row, runner = await _build_started_runner(demo_client, config=config)
    runner.health.status = ForwardTestSessionStatus.RUNNING

    candles = trending_candles(150, drift_pct=0.0, volume=1.0, seed=3, market="BTC-USDT")
    exchange_candles = _to_exchange_candles("BTC-USDT", candles)
    as_of = exchange_candles[-1].close_time
    strategy_candles = closed_strategy_candles(exchange_candles, as_of=as_of)

    await runner._evaluate_one("BTC-USDT", Timeframe.H1, strategy_candles, "trend-following")

    async with app.state.session_factory() as session:
        decisions = await ft_repo.list_decisions(session, session_id=row.id)
    assert len(decisions) == 1
    assert decisions[0].outcome == ForwardTestOutcome.NO_TRADE.value


@pytest.mark.asyncio
async def test_real_buy_executes_and_updates_portfolio_and_journal(demo_client):
    app, user, row, runner = await _build_started_runner(demo_client)
    runner.health.status = ForwardTestSessionStatus.RUNNING
    symbol = "BTC-USDT"

    candles = trending_candles(30, drift_pct=0.1, seed=2, market=symbol)
    exchange_candles = _to_exchange_candles(symbol, candles)
    as_of = exchange_candles[-1].close_time
    strategy_candles = closed_strategy_candles(exchange_candles, as_of=as_of)
    as_of = strategy_candles[-1].close_time
    signal = _buy_signal_with_stop(
        market=symbol, timeframe=Timeframe.H1, as_of=as_of, current_price=strategy_candles[-1].close
    )

    async with app.state.session_factory() as session:
        account = await app.state.demo_account_service.get_account(
            session, user, row.demo_account_id
        )
        decision = await runner._pipeline.evaluate(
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
    assert decision.outcome in (
        DecisionOutcome.RISK_APPROVED_EXECUTED,
        DecisionOutcome.RISK_REDUCED_EXECUTED,
    ), decision.reason

    await runner._record_decision(
        market=symbol,
        timeframe=Timeframe.H1,
        strategy_id="trend-following",
        decision=decision,
        market_observation_at=as_of,
    )

    async with app.state.session_factory() as session:
        journal = await ft_repo.list_decisions(session, session_id=row.id)
        assert len(journal) == 1
        assert journal[0].outcome in (
            ForwardTestOutcome.RISK_APPROVED_EXECUTED.value,
            ForwardTestOutcome.RISK_REDUCED_EXECUTED.value,
        )
        assert journal[0].order_id == decision.order_id

        positions = await app.state.demo_account_service.list_positions(
            session, account, open_only=True
        )
        assert len(positions) == 1
        assert positions[0].symbol == symbol

    await runner.stop()


# --- Critical accounting test -------------------------------------------


@pytest.mark.asyncio
async def test_accounting_equation_holds_after_a_trade(demo_client):
    """Task spec "CRITICAL ACCOUNTING TEST": starting capital + realized P&L
    + unrealized P&L - fees - slippage == equity, within tolerance. Uses the
    real `VirtualLedger.snapshot()` — the sole writer of `DemoWalletState` —
    so this proves the invariant on the actual accounting path, not a
    reimplementation of it."""
    app, user, row, runner = await _build_started_runner(demo_client)
    await runner.start()
    symbol = "BTC-USDT"

    candles = trending_candles(30, drift_pct=0.1, seed=2, market=symbol)
    exchange_candles = _to_exchange_candles(symbol, candles)
    as_of = exchange_candles[-1].close_time
    strategy_candles = closed_strategy_candles(exchange_candles, as_of=as_of)
    as_of = strategy_candles[-1].close_time
    signal = _buy_signal_with_stop(
        market=symbol, timeframe=Timeframe.H1, as_of=as_of, current_price=strategy_candles[-1].close
    )

    async with app.state.session_factory() as session:
        account = await app.state.demo_account_service.get_account(
            session, user, row.demo_account_id
        )
        await runner._pipeline.evaluate(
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
        wallet = await app.state.demo_account_service.get_wallet_state(session, account)

    # cash_value already = available + locked; portfolio_value = cash_value + asset_value.
    assert wallet.cash_value == wallet.available_balance + wallet.locked_balance
    assert wallet.portfolio_value == wallet.cash_value + wallet.asset_value
    reconstructed = (
        Decimal(str(row.starting_capital))
        + wallet.realized_pnl
        + wallet.unrealized_pnl
        - wallet.fees_paid_total
    )
    tolerance = Decimal("0.000001")
    assert abs(reconstructed - wallet.portfolio_value) <= tolerance, (
        reconstructed,
        wallet.portfolio_value,
    )
    await runner.stop()


# --- Reconciliation --------------------------------------------------------


@pytest.mark.asyncio
async def test_reconciliation_normal_on_fresh_session(demo_client):
    app, user, row, _runner = await _build_started_runner(demo_client)
    async with app.state.session_factory() as session:
        account = await app.state.demo_account_service.get_account(
            session, user, row.demo_account_id
        )
        result = await reconcile_session(session, account=account, recent_decisions=[])

    assert result.status is ReconciliationStatus.NORMAL


@pytest.mark.asyncio
async def test_reconciliation_detects_negative_wallet_and_halts(demo_client):
    # No real background reconciliation loop attached (see the note on
    # `test_paused_session_produces_no_new_decisions`) — this test drives
    # exactly one `_reconcile_once()` pass and must not race a concurrent
    # background pass that observed the wallet before it was corrupted.
    app, user, row, runner = await _build_started_runner(demo_client)
    runner.health.status = ForwardTestSessionStatus.RUNNING

    async with app.state.session_factory() as session:
        wallet = await demo_repo.get_demo_wallet(session, row.demo_account_id)
        wallet.available_balance = Decimal("-500")
        await session.commit()

    await runner._reconcile_once()
    assert runner.status is ForwardTestSessionStatus.HALTED

    async with app.state.session_factory() as session:
        persisted = await ft_repo.get_session(session, row.id)
        assert persisted.status == "HALTED"
        assert persisted.reconciliation_state == "CRITICAL"


# --- Recovery --------------------------------------------------------------


@pytest.mark.asyncio
async def test_recovery_reattaches_running_session_without_resetting_portfolio(demo_client):
    # Configured market is deliberately unknown to `MockExchangeProvider` so
    # the real background `MarketPoller` this test's `runner.start()`/
    # recovery attach never produces a real decision on its own — this test
    # manually drives exactly one decision via `_pipeline.evaluate()`
    # against a *different*, real market ("BTC-USDT") and needs that count
    # to stay exactly 1 across the simulated restart.
    config = _default_config(markets=("ZZZZ-UNKNOWN",))
    app, user, row, runner = await _build_started_runner(demo_client, config=config)
    await runner.start()
    symbol = "BTC-USDT"
    candles = trending_candles(30, drift_pct=0.1, seed=2, market=symbol)
    exchange_candles = _to_exchange_candles(symbol, candles)
    as_of = exchange_candles[-1].close_time
    strategy_candles = closed_strategy_candles(exchange_candles, as_of=as_of)
    as_of = strategy_candles[-1].close_time
    signal = _buy_signal_with_stop(
        market=symbol, timeframe=Timeframe.H1, as_of=as_of, current_price=strategy_candles[-1].close
    )
    async with app.state.session_factory() as session:
        account = await app.state.demo_account_service.get_account(
            session, user, row.demo_account_id
        )
        decision = await runner._pipeline.evaluate(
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
    await runner._record_decision(
        market=symbol,
        timeframe=Timeframe.H1,
        strategy_id="trend-following",
        decision=decision,
        market_observation_at=as_of,
    )
    async with app.state.session_factory() as session:
        wallet_before = await demo_repo.get_demo_wallet(session, row.demo_account_id)
        equity_before = wallet_before.available_balance + wallet_before.locked_balance

    # Simulate a process crash: cancel the runner's tasks directly (as
    # main.py's shutdown path does) WITHOUT calling stop() (which would
    # mark the session STOPPED — a crash is not a clean stop). Still
    # *awaited* (unlike a real crash) purely for test hygiene — an
    # un-awaited cancelled task can otherwise keep running on a
    # background aiosqlite thread past this test's own event loop
    # teardown and corrupt an unrelated later test's connection pool
    # (a real failure mode observed while writing this test suite; see
    # docs/autonomous-demo.md §16 for the same underlying aiosqlite/
    # asyncio interaction, documented there for the orchestrator).
    for task in runner._tasks:
        task.cancel()
    await asyncio.gather(*runner._tasks, return_exceptions=True)
    runner._tasks.clear()
    runner._pollers.clear()

    # "Restart": a fresh registry, recover_sessions() should reattach.
    app.state.forward_test_registry = {}
    await recover_sessions(app)
    recovered = app.state.forward_test_registry.get(str(row.id))
    assert recovered is not None
    assert recovered.status is ForwardTestSessionStatus.RUNNING
    assert len(recovered._tasks) > 0

    async with app.state.session_factory() as session:
        wallet_after = await demo_repo.get_demo_wallet(session, row.demo_account_id)
        equity_after = wallet_after.available_balance + wallet_after.locked_balance
        decisions_after = await ft_repo.list_decisions(session, session_id=row.id)

    assert equity_after == equity_before  # no corrupted balance
    assert len(decisions_after) == 1  # no duplicate trade

    for task in recovered._tasks:
        task.cancel()
    await asyncio.gather(*recovered._tasks, return_exceptions=True)


# --- Readiness ---------------------------------------------------------


@pytest.mark.asyncio
async def test_readiness_insufficient_evidence_for_fresh_session(demo_client):
    app, user, row, runner = await _build_started_runner(demo_client)

    async with app.state.session_factory() as session:
        results = await ReadinessEngine().evaluate(session, session_id=row.id)

    by_gate = {r.gate_id: r for r in results}
    assert by_gate["forward_test"].status is GateStatus.INSUFFICIENT_EVIDENCE
    assert by_gate["sample_size"].status is GateStatus.INSUFFICIENT_EVIDENCE
    assert by_gate["cost"].status is GateStatus.INSUFFICIENT_EVIDENCE
    assert by_gate["recovery"].status is GateStatus.INSUFFICIENT_EVIDENCE


@pytest.mark.asyncio
async def test_readiness_gates_become_evaluable_with_decisions(demo_client):
    app, user, row, runner = await _build_started_runner(demo_client)
    await runner.start()

    async with app.state.session_factory() as session:
        await ft_repo.record_decision(
            session,
            session_id=row.id,
            decision_id=str(uuid.uuid4()),
            market="BTC-USDT",
            timeframe="1h",
            strategy_id="trend-following",
            strategy_version="v1",
            outcome="NO_TRADE",
            reason="synthetic",
            decision_at=dt.datetime.now(dt.UTC),
        )
        await session.commit()
        results = await ReadinessEngine().evaluate(session, session_id=row.id)

    by_gate = {r.gate_id: r for r in results}
    assert by_gate["forward_test"].status is GateStatus.PASS
    # No fabricated PASS for gates that still lack their own evidence:
    assert by_gate["cost"].status is GateStatus.INSUFFICIENT_EVIDENCE
    await runner.stop()


# --- API-level smoke test ---------------------------------------------------


def test_api_create_start_pause_resume_stop(demo_client):
    _register(demo_client)
    resp = demo_client.post(
        "/api/v1/forward-testing/sessions",
        json={
            "name": "API Session",
            "starting_capital": 500000.0,
            "markets": ["BTC-USDT"],
            "timeframes": ["1h"],
            "strategy_ids": ["trend-following"],
            "use_forecast": False,
            "use_ai_advisory": False,
        },
    )
    assert resp.status_code == 201, resp.text
    session_id = resp.json()["id"]

    resp = demo_client.post(f"/api/v1/forward-testing/sessions/{session_id}/start")
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "RUNNING"

    resp = demo_client.post(f"/api/v1/forward-testing/sessions/{session_id}/pause")
    assert resp.status_code == 200
    assert resp.json()["status"] == "PAUSED"

    resp = demo_client.post(f"/api/v1/forward-testing/sessions/{session_id}/resume")
    assert resp.status_code == 200
    assert resp.json()["status"] == "RUNNING"

    resp = demo_client.post(f"/api/v1/forward-testing/sessions/{session_id}/stop")
    assert resp.status_code == 200
    assert resp.json()["status"] == "STOPPED"

    resp = demo_client.get(f"/api/v1/forward-testing/sessions/{session_id}/readiness")
    assert resp.status_code == 200
    gates = {g["gate_id"]: g["status"] for g in resp.json()["gates"]}
    assert gates["cost"] == "INSUFFICIENT_EVIDENCE"


def test_api_attempt_live_config_is_rejected(demo_client):
    _register(demo_client)
    resp = demo_client.post(
        "/api/v1/forward-testing/sessions",
        json={
            "name": "Live attempt",
            "markets": ["BTC-USDT"],
            "timeframes": ["1h"],
            "strategy_ids": ["trend-following"],
            "mode": "live",
        },
    )
    assert resp.status_code == 422
