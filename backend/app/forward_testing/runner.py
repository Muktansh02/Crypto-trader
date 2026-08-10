"""`ForwardTestRunner`: the continuously-running, DEMO-ONLY forward-test
loop. Deliberately mirrors `app.orchestrator.trading_orchestrator.
TradingOrchestrator` (candle-close-triggered `DecisionPipeline.evaluate()`,
a deterministic position-monitor loop, a reconciliation loop) — see
`docs/forward-testing.md` for exactly what's reused vs. added. The two
things `TradingOrchestrator` doesn't have that Forward Testing needs are
added here: durable, restart-recoverable session state (`ForwardTestSession`
DB row, see `recovery.py`) and a richer decision journal/metrics/drift/
reconciliation surface than a running bot's in-process-only `BotHealth`.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import uuid
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.ai_advisory.engine import LLMIntelligenceEngine
from app.core.config import Settings
from app.db import demo_repository as demo_repo
from app.db import forward_test_repository as ft_repo
from app.db.models import User
from app.decision_pipeline.models import DecisionOutcome, TradeDecision
from app.decision_pipeline.pipeline import DecisionPipeline
from app.exchanges.base import ExchangeReadOnlyClient
from app.forecasting.service import ForecastingService
from app.forward_testing.alerts import ForwardTestAlertService
from app.forward_testing.comparison import compare_forward_to_backtest
from app.forward_testing.drift import evaluate_drift
from app.forward_testing.freshness import check_freshness
from app.forward_testing.metrics import (
    compute_market_breakdown,
    compute_regime_decision_breakdown,
    compute_strategy_breakdown,
    compute_window_metrics,
)
from app.forward_testing.models import (
    AlertSeverity,
    DriftState,
    ForwardTestOutcome,
    ForwardTestSessionConfig,
    ForwardTestSessionStatus,
    MarketDataEventType,
    ReconciliationStatus,
    can_transition,
    transition,
)
from app.forward_testing.reconciliation import reconcile_session
from app.forward_testing.safety import assert_forward_test_demo_only
from app.orchestrator.market_poller import MarketPoller
from app.risk.pipeline import RiskEngine
from app.services.demo_account_service import DemoAccountService
from app.strategies.market_types import Candle as StrategyCandle
from app.strategies.market_types import Timeframe

logger = logging.getLogger(__name__)

_POLICY_HOLD_LOW_CONFIDENCE_THRESHOLD = 0.35

_OUTCOME_MAP: dict[DecisionOutcome, ForwardTestOutcome] = {
    DecisionOutcome.NO_SIGNAL: ForwardTestOutcome.NO_TRADE,
    DecisionOutcome.RISK_REJECTED: ForwardTestOutcome.RISK_REJECT,
    DecisionOutcome.RISK_APPROVED_EXECUTED: ForwardTestOutcome.RISK_APPROVED_EXECUTED,
    DecisionOutcome.RISK_REDUCED_EXECUTED: ForwardTestOutcome.RISK_REDUCED_EXECUTED,
    DecisionOutcome.EXECUTION_FAILED: ForwardTestOutcome.EXECUTION_FAILED,
}


@dataclass
class SessionHealth:
    status: ForwardTestSessionStatus = ForwardTestSessionStatus.CREATED
    started_at: dt.datetime | None = None
    last_market_event_at: dt.datetime | None = None
    last_decision_at: dt.datetime | None = None
    last_reconciliation_at: dt.datetime | None = None
    last_metrics_at: dt.datetime | None = None
    last_error: str | None = None
    last_error_at: dt.datetime | None = None
    consecutive_errors: int = 0
    decisions_evaluated: int = 0
    orders_placed: int = 0
    reconciliation_status: ReconciliationStatus = ReconciliationStatus.NORMAL
    drift_state: DriftState = DriftState.NORMAL

    def to_dict(self) -> dict:
        return {
            "status": self.status.value,
            "started_at": _iso(self.started_at),
            "last_market_event_at": _iso(self.last_market_event_at),
            "last_decision_at": _iso(self.last_decision_at),
            "last_reconciliation_at": _iso(self.last_reconciliation_at),
            "last_metrics_at": _iso(self.last_metrics_at),
            "last_error": self.last_error,
            "last_error_at": _iso(self.last_error_at),
            "consecutive_errors": self.consecutive_errors,
            "decisions_evaluated": self.decisions_evaluated,
            "orders_placed": self.orders_placed,
            "reconciliation_status": self.reconciliation_status.value,
            "drift_state": self.drift_state.value,
        }


def _iso(value: dt.datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _as_utc(value: dt.datetime) -> dt.datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=dt.UTC)


class ForwardTestRunner:
    def __init__(
        self,
        *,
        session_id: uuid.UUID,
        config: ForwardTestSessionConfig,
        settings: Settings,
        session_factory: async_sessionmaker,
        demo_account_service: DemoAccountService,
        risk_engine: RiskEngine,
        market_client: ExchangeReadOnlyClient,
        owner: User,
        demo_account_id: uuid.UUID,
        forecasting_service: ForecastingService | None = None,
        ai_engine: LLMIntelligenceEngine | None = None,
        alert_service: ForwardTestAlertService | None = None,
        git_commit: str | None = None,
    ) -> None:
        self.session_id = session_id
        self.config = config
        self.demo_account_id = demo_account_id
        self._settings = settings
        self._session_factory = session_factory
        self._demo = demo_account_service
        self._risk_engine = risk_engine
        self._market_client = market_client
        self._owner = owner
        self.owner_id = owner.id
        self._forecasting = forecasting_service
        self._ai_engine = ai_engine
        self._alerts = alert_service or ForwardTestAlertService()
        self._git_commit = git_commit

        self.health = SessionHealth()

        self._pipeline = DecisionPipeline(
            demo_account_service=demo_account_service,
            risk_engine=risk_engine,
            forecasting_service=forecasting_service if config.use_forecast else None,
            ai_engine=ai_engine if config.use_ai_advisory else None,
            market_client=market_client,
        )

        self._pollers: list[MarketPoller] = []
        self._tasks: list[asyncio.Task] = []
        self._last_exit_at: dict[tuple[str, str], dt.datetime] = {}
        self._daily_trade_count: dict[dt.date, int] = {}

    # -- Lifecycle -----------------------------------------------------

    @property
    def status(self) -> ForwardTestSessionStatus:
        return self.health.status

    async def start(self) -> None:
        assert_forward_test_demo_only(self._settings)
        if self.status is not ForwardTestSessionStatus.CREATED:
            raise RuntimeError(f"cannot start from status {self.status.value}")

        async with self._session_factory() as session:
            row = await ft_repo.get_session(session, self.session_id)
            if row is None:
                raise RuntimeError(f"forward test session {self.session_id} not found")
            await ft_repo.set_config_snapshot(
                session,
                row,
                config_snapshot=self.config.model_dump(mode="json"),
                git_commit=self._git_commit,
                forecast_version=self.config.forecast_model_id,
            )
            await ft_repo.update_session_status(session, row, status="RUNNING")
            await session.commit()

        self.health.status = transition(self.status, ForwardTestSessionStatus.RUNNING)
        self.health.started_at = dt.datetime.now(dt.UTC)
        await self._attach_loops()
        await self._alert(
            AlertSeverity.INFO, "session_started", f"Forward-test session {self.session_id} started"
        )
        logger.info("forward_test_session_started", extra={"session_id": str(self.session_id)})

    async def resume(self) -> None:
        """Also used by `recovery.py` to reattach a RUNNING/PAUSED session's
        background loops after a process restart — DOES NOT reset the
        portfolio or config snapshot (task spec "RESUME": "Resume from the
        exact persisted state. Do not reset the portfolio.")."""
        if self.status not in (ForwardTestSessionStatus.PAUSED, ForwardTestSessionStatus.CREATED):
            raise RuntimeError(f"cannot resume from status {self.status.value}")
        target = ForwardTestSessionStatus.RUNNING
        if self.status is ForwardTestSessionStatus.CREATED:
            # recovery path: session was RUNNING/PAUSED in the DB when the
            # process restarted; the in-process runner always starts fresh
            # at CREATED, so recovery.py sets the target explicitly.
            self.health.status = target
        else:
            self.health.status = transition(self.status, target)
        async with self._session_factory() as session:
            row = await ft_repo.get_session(session, self.session_id)
            if row is not None:
                await ft_repo.update_session_status(session, row, status="RUNNING")
                await session.commit()
        if not self._tasks:
            await self._attach_loops()
        await self._alert(AlertSeverity.INFO, "session_resumed", "Forward-test session resumed")

    async def pause(self) -> None:
        if self.status not in (ForwardTestSessionStatus.RUNNING,):
            raise RuntimeError(f"cannot pause from status {self.status.value}")
        self.health.status = transition(self.status, ForwardTestSessionStatus.PAUSED)
        async with self._session_factory() as session:
            row = await ft_repo.get_session(session, self.session_id)
            if row is not None:
                await ft_repo.update_session_status(session, row, status="PAUSED")
                await session.commit()
        await self._alert(AlertSeverity.INFO, "session_paused", "Forward-test session paused")

    async def stop(self, *, reason: str = "manual stop") -> None:
        if self.status in (ForwardTestSessionStatus.STOPPED,):
            return
        for poller in self._pollers:
            poller.stop()
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        self._tasks.clear()
        self._pollers.clear()

        target = (
            ForwardTestSessionStatus.STOPPED
            if can_transition(self.status, ForwardTestSessionStatus.STOPPED)
            else self.status
        )
        if target is ForwardTestSessionStatus.STOPPED:
            self.health.status = ForwardTestSessionStatus.STOPPED
        async with self._session_factory() as session:
            row = await ft_repo.get_session(session, self.session_id)
            if row is not None:
                await ft_repo.update_session_status(
                    session, row, status=self.health.status.value, stop_reason=reason
                )
                await session.commit()
        await self._alert(
            AlertSeverity.INFO, "session_stopped", f"Forward-test session stopped: {reason}"
        )
        logger.info(
            "forward_test_session_stopped",
            extra={"session_id": str(self.session_id), "reason": reason},
        )

    async def _halt(self, *, reason: str) -> None:
        if not can_transition(self.status, ForwardTestSessionStatus.HALTED):
            return
        self.health.status = transition(self.status, ForwardTestSessionStatus.HALTED)
        async with self._session_factory() as session:
            row = await ft_repo.get_session(session, self.session_id)
            if row is not None:
                await ft_repo.update_session_status(
                    session, row, status="HALTED", stop_reason=reason
                )
                await session.commit()
        await self._alert(AlertSeverity.CRITICAL, "session_halted", reason)
        logger.error(
            "forward_test_session_halted",
            extra={"session_id": str(self.session_id), "reason": reason},
        )

    async def _attach_loops(self) -> None:
        for market in self.config.markets:
            for timeframe in self.config.timeframes:
                poller = MarketPoller(
                    market_client=self._market_client,
                    market=market,
                    timeframe=timeframe,
                    poll_interval_seconds=self.config.poll_interval_seconds,
                )
                self._pollers.append(poller)
                self._tasks.append(asyncio.create_task(poller.run_forever(self._on_new_candles)))
        self._tasks.append(asyncio.create_task(self._position_monitor_loop()))
        self._tasks.append(asyncio.create_task(self._reconciliation_loop()))
        self._tasks.append(asyncio.create_task(self._analysis_loop()))

    # -- Decision loop ---------------------------------------------------

    async def _on_new_candles(
        self, market: str, timeframe: Timeframe, candles: list[StrategyCandle]
    ) -> None:
        self.health.last_market_event_at = dt.datetime.now(dt.UTC)
        # Task spec "PAUSE": data collection continues even while paused;
        # only new decisions stop. Same for HALTED.
        if self.status is not ForwardTestSessionStatus.RUNNING:
            return
        try:
            for strategy_id in self.config.strategy_ids:
                await self._evaluate_one(market, timeframe, candles, strategy_id)
            self.health.consecutive_errors = 0
        except Exception as exc:  # noqa: BLE001 - one bad evaluation must not kill the loop
            await self._record_error(str(exc))

    async def _evaluate_one(
        self, market: str, timeframe: Timeframe, candles: list[StrategyCandle], strategy_id: str
    ) -> None:
        if self._in_cooldown(market, strategy_id):
            return
        if self._daily_trade_count.get(dt.datetime.now(dt.UTC).date(), 0) >= (
            self.config.max_trades_per_day
        ):
            return

        now = dt.datetime.now(dt.UTC)
        market_observation_at = candles[-1].close_time if candles else None
        freshness = check_freshness(
            last_observation_at=market_observation_at,
            now=now,
            max_staleness_seconds=self.config.market_data_freshness.max_staleness_seconds,
        )
        if not freshness.is_fresh:
            await self._persist_decision(
                decision_id=str(uuid.uuid4()),
                market=market,
                timeframe=timeframe.value,
                strategy_id=strategy_id,
                outcome=ForwardTestOutcome.STALE_MARKET_DATA,
                reason=(
                    f"market data age {freshness.age_seconds:.1f}s exceeds "
                    f"max_staleness_seconds={freshness.max_staleness_seconds}"
                ),
                decision_at=now,
                market_observation_at=market_observation_at,
            )
            async with self._session_factory() as session:
                await ft_repo.record_market_data_event(
                    session,
                    session_id=self.session_id,
                    event_type=MarketDataEventType.STALE.value,
                    symbol=market,
                    detail={"age_seconds": freshness.age_seconds},
                )
                await session.commit()
            return

        self.health.last_decision_at = now
        async with self._session_factory() as session:
            account = await self._demo.get_account(session, self._owner, self.demo_account_id)
            decision = await self._pipeline.evaluate(
                session,
                user=self._owner,
                account=account,
                market=market,
                timeframe=timeframe,
                strategy_id=strategy_id,
                candles=candles,
                use_forecast=self.config.use_forecast,
                use_ai_advisory=self.config.use_ai_advisory,
            )
        await self._record_decision(
            market=market,
            timeframe=timeframe,
            strategy_id=strategy_id,
            decision=decision,
            market_observation_at=market_observation_at,
        )

    def _in_cooldown(self, market: str, strategy_id: str) -> bool:
        last_exit = self._last_exit_at.get((market, strategy_id))
        if last_exit is None:
            return False
        elapsed = (dt.datetime.now(dt.UTC) - last_exit).total_seconds()
        return elapsed < self.config.cooldown_seconds_after_exit

    async def _record_decision(
        self,
        *,
        market: str,
        timeframe: Timeframe,
        strategy_id: str,
        decision: TradeDecision,
        market_observation_at: dt.datetime | None,
    ) -> None:
        self.health.decisions_evaluated += 1
        outcome = _OUTCOME_MAP.get(decision.outcome, ForwardTestOutcome.NO_TRADE)
        if decision.outcome is DecisionOutcome.POLICY_HOLD:
            agreement_score = (
                decision.policy_outcome.agreement.score if decision.policy_outcome else None
            )
            outcome = (
                ForwardTestOutcome.INSUFFICIENT_CONFIDENCE
                if agreement_score is not None
                and agreement_score < _POLICY_HOLD_LOW_CONFIDENCE_THRESHOLD
                else ForwardTestOutcome.HOLD
            )

        regime = None
        if decision.strategy_signal is not None:
            fp = decision.strategy_signal.fingerprint()
            self.health.last_market_event_at = self.health.last_market_event_at
            del fp  # tracked for audit only; structural dedup already prevents re-trigger

        llm_stance = None
        llm_model = None
        if decision.ai_decision is not None:
            llm_model = self.config.llm_model
            if decision.ai_decision.decision is not None:
                llm_stance = decision.ai_decision.decision.action.value

        forecast_direction = None
        forecast_confidence = None
        forecast_model_version = None
        if decision.forecast is not None:
            _direction = decision.forecast.direction
            forecast_direction = _direction.value if _direction is not None else None
            forecast_confidence = (
                float(decision.forecast.uncertainty_score)
                if decision.forecast.uncertainty_score is not None
                else None
            )
            forecast_model_version = decision.forecast.model.model_version

        risk_status = decision.risk_decision.status.value if decision.risk_decision else None

        if decision.outcome in (
            DecisionOutcome.RISK_APPROVED_EXECUTED,
            DecisionOutcome.RISK_REDUCED_EXECUTED,
        ):
            self.health.orders_placed += 1
            today = dt.datetime.now(dt.UTC).date()
            self._daily_trade_count[today] = self._daily_trade_count.get(today, 0) + 1

        await self._persist_decision(
            decision_id=decision.decision_id,
            market=market,
            timeframe=timeframe.value,
            strategy_id=strategy_id,
            outcome=outcome,
            reason=decision.reason,
            decision_at=decision.as_of,
            market_observation_at=market_observation_at,
            regime=regime,
            forecast_direction=forecast_direction,
            forecast_confidence=forecast_confidence,
            forecast_model_version=forecast_model_version,
            llm_stance=llm_stance,
            llm_model=llm_model,
            risk_status=risk_status,
            order_id=decision.order_id,
            evidence=decision.to_audit_payload(),
        )

    async def _persist_decision(
        self,
        *,
        decision_id: str,
        market: str,
        timeframe: str | None,
        strategy_id: str,
        outcome: ForwardTestOutcome,
        reason: str,
        decision_at: dt.datetime,
        market_observation_at: dt.datetime | None = None,
        regime: str | None = None,
        forecast_direction: str | None = None,
        forecast_confidence: float | None = None,
        forecast_model_version: str | None = None,
        llm_stance: str | None = None,
        llm_model: str | None = None,
        risk_status: str | None = None,
        order_id: str | None = None,
        evidence: dict | None = None,
    ) -> None:
        execution_latency_ms = None
        order_at = None
        fill_at = None
        if order_id is not None:
            async with self._session_factory() as session:
                order = await demo_repo.get_order(session, order_id)
                if order is not None:
                    order_at = order.submitted_at
                    fill_at = order.filled_at
                    if order_at is not None and market_observation_at is not None:
                        # sqlite (the test/dev backend) does not persist
                        # tzinfo even on a `DateTime(timezone=True)` column
                        # — normalize both sides to UTC-aware before
                        # subtracting rather than assuming the DB round
                        # -trip preserved it (mirrors app.domain.market's
                        # own naive->UTC normalization pattern).
                        execution_latency_ms = (
                            _as_utc(order_at) - _as_utc(market_observation_at)
                        ).total_seconds() * 1000.0

        async with self._session_factory() as session:
            await ft_repo.record_decision(
                session,
                session_id=self.session_id,
                decision_id=decision_id,
                market=market,
                timeframe=timeframe,
                strategy_id=strategy_id,
                strategy_version=self.config.experiment_id or "v1",
                outcome=outcome.value,
                reason=reason,
                decision_at=decision_at,
                regime=regime,
                forecast_direction=forecast_direction,
                forecast_confidence=forecast_confidence,
                forecast_model_version=forecast_model_version,
                llm_stance=llm_stance,
                llm_model=llm_model,
                risk_status=risk_status,
                order_id=order_id,
                market_observation_at=market_observation_at,
                order_at=order_at,
                fill_at=fill_at,
                execution_latency_ms=execution_latency_ms,
                evidence=evidence,
            )
            await session.commit()

    async def _record_error(self, message: str) -> None:
        self.health.last_error = message
        self.health.last_error_at = dt.datetime.now(dt.UTC)
        self.health.consecutive_errors += 1
        logger.warning(
            "forward_test_decision_error",
            extra={"session_id": str(self.session_id), "error": message},
        )
        if self.health.consecutive_errors >= self.config.max_consecutive_errors_before_halt:
            await self._halt(
                reason=f"{self.health.consecutive_errors} consecutive decision-evaluation errors"
            )

    # -- Position monitor (deterministic, never LLM-gated) -----------------

    async def _position_monitor_loop(self) -> None:
        while True:
            try:
                await self._monitor_positions_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - must not kill the loop
                logger.warning("forward_test_position_monitor_failed", exc_info=True)
            await asyncio.sleep(self.config.position_monitor_interval_seconds)

    async def _monitor_positions_once(self) -> None:
        async with self._session_factory() as session:
            account = await self._demo.get_account(session, self._owner, self.demo_account_id)
            positions = await self._demo.list_positions(session, account, open_only=True)
            symbols = {p.symbol for p in positions}
            for symbol in symbols:
                outcomes = await self._demo.evaluate_open_orders(session, account, symbol)
                for outcome in outcomes:
                    if outcome.fills:
                        strategy_id = outcome.order.strategy_id
                        if strategy_id is not None:
                            self._last_exit_at[(symbol, strategy_id)] = dt.datetime.now(dt.UTC)
            await session.commit()

    # -- Reconciliation ----------------------------------------------------

    async def _reconciliation_loop(self) -> None:
        # Deferred first pass — see the identical note on `_analysis_loop`.
        # A just-started session has nothing to reconcile yet, and running
        # this immediately at t=0 concurrently with the market poller(s)
        # and position monitor's own first pass was the dominant
        # contributor to sqlite (test/dev only) lock contention when a
        # session is stopped again almost immediately after starting.
        await asyncio.sleep(self.config.reconciliation_interval_seconds)
        while True:
            try:
                await self._reconcile_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("forward_test_reconciliation_failed", exc_info=True)
            await asyncio.sleep(self.config.reconciliation_interval_seconds)

    async def _reconcile_once(self) -> None:
        async with self._session_factory() as session:
            account = await self._demo.get_account(session, self._owner, self.demo_account_id)
            recent_decisions = await ft_repo.list_decisions(
                session, session_id=self.session_id, limit=200
            )
            result = await reconcile_session(
                session, account=account, recent_decisions=recent_decisions
            )
            await ft_repo.record_reconciliation_run(
                session,
                session_id=self.session_id,
                status=result.status.value,
                mismatches=result.mismatches,
                detail=result.detail,
            )
            row = await ft_repo.get_session(session, self.session_id)
            if row is not None:
                await ft_repo.set_reconciliation_state(session, row, state=result.status.value)
            await session.commit()

        self.health.reconciliation_status = result.status
        self.health.last_reconciliation_at = dt.datetime.now(dt.UTC)
        if result.status is ReconciliationStatus.CRITICAL:
            await self._alert(
                AlertSeverity.CRITICAL,
                "reconciliation_critical",
                f"Reconciliation CRITICAL: {result.mismatches}",
            )
            await self._halt(reason="reconciliation CRITICAL mismatch")
        elif result.status is ReconciliationStatus.WARNING:
            await self._alert(
                AlertSeverity.WARNING,
                "reconciliation_warning",
                f"Reconciliation WARNING: {result.mismatches}",
            )

    # -- Metrics + drift + comparison ---------------------------------------

    async def _analysis_loop(self) -> None:
        # Unlike the other loops, this one sleeps *before* its first pass:
        # it performs many sequential writes (one per rolling
        # window/market/strategy/regime scope) in a single session, so
        # running it immediately at start() — concurrently with the
        # market poller(s), position monitor, and reconciliation loop all
        # also firing their own first pass at t=0 — is both the least
        # time-critical of the four loops (there's nothing to analyze yet)
        # and the heaviest single transaction, making it the main
        # contributor to sqlite's (test/dev only) single-writer lock
        # contention under concurrent asyncio tasks.
        await asyncio.sleep(self.config.metrics_refresh_interval_seconds)
        while True:
            try:
                await self._run_analysis_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("forward_test_analysis_failed", exc_info=True)
            await asyncio.sleep(self.config.metrics_refresh_interval_seconds)

    async def _run_analysis_once(self) -> None:
        now = dt.datetime.now(dt.UTC)
        async with self._session_factory() as session:
            account = await self._demo.get_account(session, self._owner, self.demo_account_id)
            trades = await demo_repo.list_demo_trades(session, account.id, limit=100_000)
            snapshots = await demo_repo.list_portfolio_snapshots(session, account.id, limit=100_000)
            starting_capital = Decimal(str(self.config.starting_capital))

            for window in ("24h", "7d", "30d", "all"):
                scoped = compute_window_metrics(
                    trades=trades,
                    snapshots=snapshots,
                    starting_capital=starting_capital,
                    window=window,
                    now=now,
                    minimum_sample_size=self.config.drift_thresholds.minimum_sample_size,
                )
                await ft_repo.save_metrics_snapshot(
                    session,
                    session_id=self.session_id,
                    window=scoped.window,
                    scope_type=scoped.scope_type,
                    scope_value=scoped.scope_value,
                    sample_size=scoped.sample_size,
                    insufficient_sample=scoped.insufficient_sample,
                    metrics=scoped.metrics,
                )

            for scoped in compute_market_breakdown(
                trades=trades,
                snapshots=snapshots,
                starting_capital=starting_capital,
                now=now,
                minimum_sample_size=self.config.drift_thresholds.minimum_sample_size,
            ):
                await ft_repo.save_metrics_snapshot(
                    session,
                    session_id=self.session_id,
                    window=scoped.window,
                    scope_type=scoped.scope_type,
                    scope_value=scoped.scope_value,
                    sample_size=scoped.sample_size,
                    insufficient_sample=scoped.insufficient_sample,
                    metrics=scoped.metrics,
                )
            for scoped in compute_strategy_breakdown(
                trades=trades,
                snapshots=snapshots,
                starting_capital=starting_capital,
                now=now,
                minimum_sample_size=self.config.drift_thresholds.minimum_sample_size,
            ):
                await ft_repo.save_metrics_snapshot(
                    session,
                    session_id=self.session_id,
                    window=scoped.window,
                    scope_type=scoped.scope_type,
                    scope_value=scoped.scope_value,
                    sample_size=scoped.sample_size,
                    insufficient_sample=scoped.insufficient_sample,
                    metrics=scoped.metrics,
                )

            recent_decisions_for_regime = await ft_repo.list_decisions(
                session, session_id=self.session_id, limit=5000
            )
            regime_breakdown = compute_regime_decision_breakdown(recent_decisions_for_regime)
            for regime, outcome_counts in regime_breakdown.items():
                await ft_repo.save_metrics_snapshot(
                    session,
                    session_id=self.session_id,
                    window="all",
                    scope_type="regime",
                    scope_value=regime,
                    sample_size=sum(outcome_counts.values()),
                    insufficient_sample=sum(outcome_counts.values())
                    < self.config.drift_thresholds.minimum_sample_size,
                    metrics={"outcome_counts": outcome_counts},
                )

            all_window = compute_window_metrics(
                trades=trades,
                snapshots=snapshots,
                starting_capital=starting_capital,
                window="all",
                now=now,
                minimum_sample_size=self.config.drift_thresholds.minimum_sample_size,
            )

            assessment = evaluate_drift(
                all_trades=trades,
                equity_curve=[s.portfolio_value for s in snapshots],
                thresholds=self.config.drift_thresholds,
            )
            row = await ft_repo.get_session(session, self.session_id)
            baseline_backtest = None
            if row is not None and row.baseline_backtest_id is not None:
                baseline_backtest = await demo_repo.get_backtest(session, row.baseline_backtest_id)
            comparison = compare_forward_to_backtest(
                baseline_backtest=baseline_backtest,
                forward_metrics=all_window,
                thresholds=self.config.drift_thresholds,
            )
            if row is not None:
                await ft_repo.set_drift_state(session, row, state=assessment.state.value)
            await session.commit()

        self.health.last_metrics_at = now
        previous_drift = self.health.drift_state
        self.health.drift_state = assessment.state

        if assessment.state is DriftState.HALTED and previous_drift is not DriftState.HALTED:
            await self._alert(
                AlertSeverity.CRITICAL, "drift_halted", f"Drift HALTED: {assessment.reasons}"
            )
            await self._halt(reason=f"drift detection: {assessment.reasons}")
        elif assessment.state is DriftState.DEGRADED and previous_drift is not DriftState.DEGRADED:
            await self._alert(
                AlertSeverity.WARNING, "drift_degraded", f"Drift DEGRADED: {assessment.reasons}"
            )
        elif assessment.state is DriftState.WATCH and previous_drift is DriftState.NORMAL:
            await self._alert(
                AlertSeverity.INFO, "drift_watch", f"Drift WATCH: {assessment.reasons}"
            )

        if comparison.divergence_detected:
            await self._alert(
                AlertSeverity.WARNING,
                "backtest_forward_divergence",
                f"BACKTEST_FORWARD_DIVERGENCE: {comparison.reasons}",
                payload={"backtest": comparison.backtest, "forward": comparison.forward},
            )

    async def _alert(
        self, severity: AlertSeverity, alert_type: str, message: str, payload: dict | None = None
    ) -> None:
        async with self._session_factory() as session:
            await self._alerts.emit(
                session,
                session_id=self.session_id,
                severity=severity,
                alert_type=alert_type,
                message=message,
                payload=payload,
            )
            await session.commit()
