"""`TradingOrchestrator`: the continuously-running loop that ties the Market
Poller, Decision Pipeline, and existing `DemoAccountService.evaluate_open_orders`
position monitor together into one DEMO-ONLY autonomous bot.

    MarketPoller (per market/timeframe)
        -> on new closed candle -> DecisionPipeline.evaluate() per configured strategy
    Position monitor (interval timer)
        -> DemoAccountService.evaluate_open_orders() per open-position symbol
           (deterministic stop-loss/take-profit/trailing-stop — never LLM-gated)
    Reconciliation (interval timer)
        -> sanity-checks demo account state; HALTS new trades on mismatch

See `docs/autonomous-demo.md` for the full design and known limitations —
this is a deliberately scoped implementation of `ROADMAP.md` Phase 10's
orchestration requirements, not the full external task spec's every item
(no multi-bot supervisor, no WebSocket dashboard push, no external alerting
integrations — see that doc's "Known Limitations").
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.ai_advisory.engine import LLMIntelligenceEngine
from app.core.config import Settings
from app.db.models import User
from app.decision_pipeline.models import DecisionOutcome, TradeDecision
from app.decision_pipeline.pipeline import DecisionPipeline
from app.exchanges.base import ExchangeReadOnlyClient
from app.forecasting.service import ForecastingService
from app.orchestrator.config import BotConfig
from app.orchestrator.market_poller import MarketPoller
from app.orchestrator.safety import assert_demo_only
from app.orchestrator.state import BotHealth, BotState, can_transition, transition
from app.risk.pipeline import RiskEngine
from app.services.demo_account_service import DemoAccountService
from app.strategies.market_types import Candle as StrategyCandle
from app.strategies.market_types import Timeframe

logger = logging.getLogger(__name__)


class TradingOrchestrator:
    def __init__(
        self,
        *,
        config: BotConfig,
        settings: Settings,
        session_factory: async_sessionmaker,
        demo_account_service: DemoAccountService,
        risk_engine: RiskEngine,
        market_client: ExchangeReadOnlyClient,
        owner: User,
        forecasting_service: ForecastingService | None = None,
        ai_engine: LLMIntelligenceEngine | None = None,
    ) -> None:
        self.config = config
        self._settings = settings
        self._session_factory = session_factory
        self._demo = demo_account_service
        self._risk_engine = risk_engine
        self._market_client = market_client
        self._owner = owner
        self.owner_id = owner.id
        self.health = BotHealth(markets=tuple(m.market for m in config.enabled_markets()))

        self._pipeline = DecisionPipeline(
            demo_account_service=demo_account_service,
            risk_engine=risk_engine,
            forecasting_service=forecasting_service if config.use_forecast else None,
            ai_engine=ai_engine if config.use_ai_advisory else None,
            market_client=market_client,
        )

        self._pollers: list[MarketPoller] = []
        self._tasks: list[asyncio.Task] = []
        self._trading_paused = False
        self._recent_decision_fingerprints: dict[str, dt.datetime] = {}
        self._last_exit_at: dict[tuple[str, str], dt.datetime] = {}
        self._daily_trade_count: dict[dt.date, int] = {}

    # -- Lifecycle ---------------------------------------------------------

    async def start(self) -> None:
        assert_demo_only(self._settings)
        if self.health.state not in (BotState.STOPPED, BotState.HALTED):
            raise RuntimeError(f"cannot start from state {self.health.state.value}")
        self.health.state = transition(self.health.state, BotState.STARTING)
        self.health.last_error = None
        self.health.consecutive_errors = 0

        for market_cfg in self.config.enabled_markets():
            for timeframe in market_cfg.timeframes:
                poller = MarketPoller(
                    market_client=self._market_client,
                    market=market_cfg.market,
                    timeframe=timeframe,
                    poll_interval_seconds=self.config.poll_interval_seconds,
                )
                self._pollers.append(poller)
                self._tasks.append(asyncio.create_task(poller.run_forever(self._on_new_candles)))

        self._tasks.append(asyncio.create_task(self._position_monitor_loop()))
        self._tasks.append(asyncio.create_task(self._reconciliation_loop()))

        self.health.started_at = dt.datetime.now(dt.UTC)
        self._trading_paused = False
        self.health.state = transition(self.health.state, BotState.RUNNING)
        logger.info("orchestrator_started", extra={"bot_id": self.config.bot_id})

    async def pause(self) -> None:
        if self.health.state not in (BotState.RUNNING, BotState.DEGRADED):
            raise RuntimeError(f"cannot pause from state {self.health.state.value}")
        self._trading_paused = True
        self.health.state = transition(self.health.state, BotState.PAUSED)
        logger.info("orchestrator_paused", extra={"bot_id": self.config.bot_id})

    async def resume(self) -> None:
        if self.health.state is not BotState.PAUSED:
            raise RuntimeError(f"cannot resume from state {self.health.state.value}")
        self._trading_paused = False
        self.health.state = transition(self.health.state, BotState.RUNNING)
        logger.info("orchestrator_resumed", extra={"bot_id": self.config.bot_id})

    async def stop(self) -> None:
        """Graceful shutdown: stop new signal generation and new orders,
        preserve open positions (never auto-closed), persist nothing extra
        (the DB already holds all state)."""
        if self.health.state in (BotState.STOPPED,):
            return
        self.health.state = transition(self.health.state, BotState.SHUTTING_DOWN)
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
        self.health.state = transition(self.health.state, BotState.STOPPED)
        logger.info("orchestrator_stopped", extra={"bot_id": self.config.bot_id})

    async def emergency_stop(self, *, actor: str, reason: str) -> None:
        """Blocks all new entries immediately, activates the *real*
        RiskEngine emergency-stop controller (so every other consumer of
        this RiskEngine instance is halted too, not just this orchestrator),
        and requires an explicit `reset_emergency_stop()` to resume."""
        self._trading_paused = True
        with self._risk_engine.state.lock:
            self._risk_engine.state.emergency_stop.activate(
                actor=actor, reason=reason, at=dt.datetime.now(dt.UTC)
            )
        if can_transition(self.health.state, BotState.HALTED):
            self.health.state = transition(self.health.state, BotState.HALTED)
        # If the current state can't transition to HALTED (e.g. already
        # STOPPED/SHUTTING_DOWN), the label is left as-is — but the real
        # safety mechanism, RiskEngine.state.emergency_stop, is already
        # active above regardless of this orchestrator's own state label.
        logger.warning(
            "orchestrator_emergency_stop", extra={"bot_id": self.config.bot_id, "reason": reason}
        )

    async def reset_emergency_stop(self, *, actor: str, reason: str) -> None:
        with self._risk_engine.state.lock:
            self._risk_engine.state.emergency_stop.deactivate(
                actor=actor, reason=reason, at=dt.datetime.now(dt.UTC)
            )
        if self.health.state is BotState.HALTED:
            self.health.state = BotState.STOPPED
        self._trading_paused = False
        logger.info("orchestrator_emergency_stop_reset", extra={"bot_id": self.config.bot_id})

    # -- Candle-driven decision loop ---------------------------------------

    async def _on_new_candles(
        self, market: str, timeframe: Timeframe, candles: list[StrategyCandle]
    ) -> None:
        self.health.last_market_event_at = dt.datetime.now(dt.UTC)
        if self._trading_paused or self.health.state not in (BotState.RUNNING,):
            return

        try:
            for strategy_id in self.config.strategy_ids:
                await self._evaluate_one(market, timeframe, candles, strategy_id)
            self.health.consecutive_errors = 0
        except Exception as exc:  # noqa: BLE001 - one bad evaluation must not kill the loop
            self._record_error(str(exc))

    async def _evaluate_one(
        self, market: str, timeframe: Timeframe, candles: list[StrategyCandle], strategy_id: str
    ) -> None:
        if self._in_cooldown(market, strategy_id):
            return
        if self._daily_trade_count.get(dt.datetime.now(dt.UTC).date(), 0) >= (
            self.config.max_trades_per_day
        ):
            return

        self.health.last_strategy_evaluation_at = dt.datetime.now(dt.UTC)
        async with self._session_factory() as session:
            account = await self._demo.get_account(
                session, self._owner, self.config.demo_account_id
            )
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
        self._record_decision(market, strategy_id, decision)

    def _in_cooldown(self, market: str, strategy_id: str) -> bool:
        last_exit = self._last_exit_at.get((market, strategy_id))
        if last_exit is None:
            return False
        elapsed = (dt.datetime.now(dt.UTC) - last_exit).total_seconds()
        return elapsed < self.config.cooldown_seconds_after_exit

    def _record_decision(self, market: str, strategy_id: str, decision: TradeDecision) -> None:
        self.health.decisions_evaluated += 1
        if decision.strategy_signal is not None:
            fp = decision.strategy_signal.fingerprint()
            # Decision deduplication: a repeated identical signal within the
            # same minute bucket (Signal.fingerprint()'s own granularity)
            # must not re-evaluate/re-order — already-seen fingerprints are
            # simply not re-processed here since the same closed candle
            # never re-triggers this callback (MarketPoller's high-water
            # mark), but we still track it for audit/inspection.
            self._recent_decision_fingerprints[fp] = dt.datetime.now(dt.UTC)
        if decision.outcome in (
            DecisionOutcome.RISK_APPROVED_EXECUTED,
            DecisionOutcome.RISK_REDUCED_EXECUTED,
        ):
            self.health.last_order_at = dt.datetime.now(dt.UTC)
            self.health.orders_placed += 1
            today = dt.datetime.now(dt.UTC).date()
            self._daily_trade_count[today] = self._daily_trade_count.get(today, 0) + 1

    def _record_error(self, message: str) -> None:
        self.health.last_error = message
        self.health.last_error_at = dt.datetime.now(dt.UTC)
        self.health.consecutive_errors += 1
        logger.warning(
            "orchestrator_decision_error",
            extra={"bot_id": self.config.bot_id, "error": message},
        )
        if self.health.consecutive_errors >= self.config.max_consecutive_errors_before_halt:
            if self.health.state is BotState.RUNNING:
                self.health.state = transition(self.health.state, BotState.DEGRADED)
            logger.error(
                "orchestrator_degraded_repeated_errors",
                extra={
                    "bot_id": self.config.bot_id,
                    "consecutive_errors": self.health.consecutive_errors,
                },
            )

    # -- Position monitor (deterministic, never LLM-gated) ------------------

    async def _position_monitor_loop(self) -> None:
        while True:
            try:
                await self._monitor_positions_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - must not kill the loop
                logger.warning("position_monitor_failed", exc_info=True)
            await asyncio.sleep(self.config.position_monitor_interval_seconds)

    async def _monitor_positions_once(self) -> None:
        async with self._session_factory() as session:
            account = await self._demo.get_account(
                session, self._owner, self.config.demo_account_id
            )
            positions = await self._demo.list_positions(session, account, open_only=True)
            symbols = {p.symbol for p in positions}
            for symbol in symbols:
                outcomes = await self._demo.evaluate_open_orders(session, account, symbol)
                for outcome in outcomes:
                    if outcome.fills:
                        self.health.last_fill_at = dt.datetime.now(dt.UTC)
                        # A stop-loss/take-profit fill that fully closes the
                        # position starts this market/strategy's cooldown.
                        strategy_id = outcome.order.strategy_id
                        if strategy_id is not None:
                            self._last_exit_at[(symbol, strategy_id)] = dt.datetime.now(dt.UTC)
            await session.commit()

    # -- Reconciliation ------------------------------------------------------

    async def _reconciliation_loop(self) -> None:
        while True:
            try:
                await self._reconcile_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("reconciliation_failed", exc_info=True)
            await asyncio.sleep(self.config.reconciliation_interval_seconds)

    async def _reconcile_once(self) -> None:
        """Minimal internal-consistency check: wallet/portfolio arithmetic
        must not be negative or NaN. A real cross-check against exchange
        state doesn't apply in DEMO mode (there is no external ledger to
        reconcile against) — see `docs/autonomous-demo.md` for the fuller
        reconciliation this stands in for."""
        async with self._session_factory() as session:
            account = await self._demo.get_account(
                session, self._owner, self.config.demo_account_id
            )
            wallet = await self._demo.get_wallet_state(session, account)
            ok = (
                wallet.available_balance >= 0
                and wallet.portfolio_value >= 0
                and wallet.cash_value >= 0
            )
            self.health.reconciliation_ok = ok
            self.health.last_reconciliation_at = dt.datetime.now(dt.UTC)
            if not ok and self.health.state is BotState.RUNNING:
                self._trading_paused = True
                self.health.state = transition(self.health.state, BotState.HALTED)
                logger.error(
                    "reconciliation_mismatch_halting", extra={"bot_id": self.config.bot_id}
                )
