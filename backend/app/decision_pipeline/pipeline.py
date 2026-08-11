"""`DecisionPipeline.evaluate()`: one full pass of `ROADMAP.md` Phase 10's
Decision Pipeline for a single (market, timeframe, strategy) combination.

    Strategy Signal
        -> [optional] Forecast (ForecastingService, never a trade trigger)
        -> [optional, only when the signal is directional] AI Advisory
           (LLMIntelligenceEngine, event-triggered — never called on a HOLD)
        -> DefaultDecisionPolicy.combine() -> PolicyOutcome
           (Strategy+Forecast+LLM agreement; an LLM-only opinion can never
           be sufficient on its own — ADR-004; this *is* the "Signal
           Aggregator" ROADMAP.md Phase 10 calls for, reused rather than
           reimplemented — see DECISIONS.md ADR-032)
        -> RiskEngine.evaluate() -> RiskDecision (APPROVE/REDUCE/REJECT,
           never expand — the mandatory, non-bypassable gate)
        -> [only if approved/reduced] DemoAccountService.place_order()
           (+ best-effort stop-loss/take-profit bracket orders)
        -> TradeDecision, persisted as one `ExecutionEvent` audit record

Every branch that stops short of execution (HOLD, policy-downgrade,
risk-rejection, execution failure) still returns a `TradeDecision` and is
still persisted — `ROADMAP.md` Phase 10's acceptance criterion is that
*every* decision, traded or not, is reconstructable from the audit log.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_advisory.decision import DecisionStatus, LLMRawDecision
from app.ai_advisory.engine import LLMIntelligenceEngine
from app.ai_advisory.evidence import EvidenceFreshness, PortfolioEvidence, RiskContextEvidence
from app.ai_advisory.evidence_builder import build_evidence
from app.ai_advisory.policy import DefaultDecisionPolicy
from app.db import demo_repository as demo_repo
from app.db.models import DemoAccount, User
from app.decision_pipeline.models import DecisionOutcome, TradeDecision
from app.domain.position import PositionSide, PositionState, flat_position
from app.domain.risk import RiskDecision as RiskEngineDecision
from app.domain.risk import RiskStatus
from app.domain.signal import MarketRegime, Signal, SignalAction
from app.domain.trading import OrderSide as DemoOrderSide
from app.domain.trading import OrderType
from app.exchanges.base import ExchangeReadOnlyClient
from app.forecasting.schema import Forecast, ForecastDirection, ForecastHorizon, ForecastStatus
from app.forecasting.service import ForecastingService
from app.risk.context import RiskDecisionContext
from app.risk.pipeline import RiskEngine
from app.services.demo_account_service import DemoAccountService
from app.strategies.base import StrategyContext, build_config
from app.strategies.market_types import Candle as StrategyCandle
from app.strategies.market_types import MarketDataWindow, Timeframe
from app.strategies.regime import detect_regime
from app.strategies.registry import default_registry

logger = logging.getLogger(__name__)

# Placeholder only when no market client is injected (e.g. some tests) —
# not a verified real CoinDCX BTC/USDT spread. See `_spread_pct` docstring.
_PLACEHOLDER_SPREAD_PCT = 0.05

_FORECAST_HORIZON_SECONDS: dict[ForecastHorizon, int] = {
    ForecastHorizon.M5: 5 * 60,
    ForecastHorizon.M15: 15 * 60,
    ForecastHorizon.M30: 30 * 60,
}
_FORECAST_DIRECTION_TO_SIGNAL_ACTION: dict[ForecastDirection, SignalAction] = {
    ForecastDirection.UP: SignalAction.BUY,
    ForecastDirection.DOWN: SignalAction.SELL,
    ForecastDirection.FLAT: SignalAction.HOLD,
}


class DecisionPipeline:
    """Stateless-per-call orchestration. All state (capital, positions,
    circuit breakers) lives in the injected `DemoAccountService`/`RiskEngine`
    — this class only sequences calls to them and records the outcome."""

    def __init__(
        self,
        *,
        demo_account_service: DemoAccountService,
        risk_engine: RiskEngine,
        forecasting_service: ForecastingService | None = None,
        ai_engine: LLMIntelligenceEngine | None = None,
        market_client: ExchangeReadOnlyClient | None = None,
    ) -> None:
        self._demo = demo_account_service
        self._risk_engine = risk_engine
        self._forecasting = forecasting_service
        self._ai_engine = ai_engine
        self._market_client = market_client

    async def evaluate(
        self,
        session: AsyncSession,
        *,
        user: User,
        account: DemoAccount,
        market: str,
        timeframe: Timeframe,
        strategy_id: str,
        candles: list[StrategyCandle],
        use_forecast: bool = True,
        use_ai_advisory: bool = True,
        signal_override: tuple[Signal, MarketRegime] | None = None,
    ) -> TradeDecision:
        """`signal_override`: skip strategy-signal generation and use an
        already-produced `(Signal, MarketRegime)` instead — for a caller
        that already has one (e.g. a future backtest/replay integration) or
        for tests exercising the policy/risk/execution stages in isolation
        from strategy-generation's own data-dependent behavior."""
        as_of = candles[-1].close_time if candles else datetime.now(UTC)

        if signal_override is None and len(candles) < 2:
            return TradeDecision(
                as_of=as_of,
                market=market,
                timeframe=timeframe,
                strategy_id=strategy_id,
                outcome=DecisionOutcome.NO_SIGNAL,
                reason="insufficient candle history to evaluate a strategy",
            )

        if signal_override is not None:
            signal, regime = signal_override
        else:
            signal, regime = self._generate_signal(
                market=market, timeframe=timeframe, strategy_id=strategy_id, candles=candles
            )

        if signal.action is SignalAction.HOLD:
            decision = TradeDecision(
                as_of=as_of,
                market=market,
                timeframe=timeframe,
                strategy_id=strategy_id,
                strategy_signal=signal,
                outcome=DecisionOutcome.NO_SIGNAL,
                reason=signal.reason or "strategy signal is HOLD",
            )
            await self._persist(session, account=account, decision=decision)
            return decision

        current_price = candles[-1].close
        position = await self._current_position(session, account, market)

        forecast = None
        if use_forecast and self._forecasting is not None:
            forecast = await self._safe_forecast(session, market=market, timeframe=timeframe)

        llm_decision: LLMRawDecision | None = None
        ai_decision_ctx = None
        if use_ai_advisory and self._ai_engine is not None:
            ai_decision_ctx = await self._safe_ai_analysis(
                session,
                account=account,
                market=market,
                timeframe=timeframe,
                signal=signal,
                regime=regime,
                current_price=current_price,
                forecast=forecast,
                as_of=as_of,
            )
            if ai_decision_ctx is not None and ai_decision_ctx.status is DecisionStatus.VALID:
                llm_decision = ai_decision_ctx.decision

        evidence = build_evidence(
            market=market,
            timeframe=timeframe,
            as_of=as_of,
            current_price=current_price,
            price_source="orchestrator-candle-close",
            regime=regime,
            regime_timestamp=as_of,
            strategy_signals=[signal],
            forecast=_forecast_to_evidence(forecast, as_of=as_of),
            portfolio=await self._portfolio_evidence(session, account, as_of=as_of),
            risk_context=self._risk_context_evidence(as_of=as_of),
        )
        policy_outcome = DefaultDecisionPolicy().combine(evidence, llm_decision)

        if policy_outcome.suggested_action is not signal.action:
            decision = TradeDecision(
                as_of=as_of,
                market=market,
                timeframe=timeframe,
                strategy_id=strategy_id,
                strategy_signal=signal,
                forecast=forecast,
                ai_decision=ai_decision_ctx,
                policy_outcome=policy_outcome,
                outcome=DecisionOutcome.POLICY_HOLD,
                reason=policy_outcome.explanation,
            )
            await self._persist(session, account=account, decision=decision)
            return decision

        risk_ctx = await self._build_risk_context(
            signal=signal,
            position=position,
            current_price=current_price,
            as_of=as_of,
            evidence_agreement_score=policy_outcome.agreement.score,
        )
        risk_decision = self._risk_engine.evaluate(risk_ctx)

        if risk_decision.status is RiskStatus.REJECTED:
            decision = TradeDecision(
                as_of=as_of,
                market=market,
                timeframe=timeframe,
                strategy_id=strategy_id,
                strategy_signal=signal,
                forecast=forecast,
                ai_decision=ai_decision_ctx,
                policy_outcome=policy_outcome,
                risk_decision=risk_decision,
                outcome=DecisionOutcome.RISK_REJECTED,
                reason=risk_decision.reason,
            )
            await self._persist(session, account=account, decision=decision)
            return decision

        decision = await self._execute(
            session,
            user=user,
            account=account,
            market=market,
            timeframe=timeframe,
            strategy_id=strategy_id,
            signal=signal,
            forecast=forecast,
            ai_decision_ctx=ai_decision_ctx,
            policy_outcome=policy_outcome,
            risk_decision=risk_decision,
            as_of=as_of,
        )
        await self._persist(session, account=account, decision=decision)
        return decision

    # -- Steps -----------------------------------------------------------

    def _generate_signal(
        self, *, market: str, timeframe: Timeframe, strategy_id: str, candles: list[StrategyCandle]
    ) -> tuple[Signal, MarketRegime]:
        registry = default_registry()
        cls = registry.get(strategy_id)
        config = build_config(cls.parameter_specs(), strategy_id=strategy_id, strategy_version="v1")
        strategy = cls(config)
        strategy.initialize()

        window = MarketDataWindow(
            market=market, timeframe=timeframe, as_of=candles[-1].close_time, candles=tuple(candles)
        )
        features = strategy.calculate_features(window)
        context = StrategyContext(
            as_of=window.as_of,
            primary_market=market,
            windows={timeframe: window},
            position=flat_position(market),
            config=config,
        )
        signal = strategy.generate_signal(context, features)
        regime = detect_regime(features).regime
        return signal, regime

    async def _current_position(
        self, session: AsyncSession, account: DemoAccount, market: str
    ) -> PositionState:
        positions = await self._demo.list_positions(session, account, open_only=True)
        for p in positions:
            if p.symbol == market and p.quantity > 0:
                return PositionState(
                    market=market,
                    side=PositionSide.LONG,
                    quantity=float(p.quantity),
                    average_entry_price=float(p.average_entry_price),
                )
        return flat_position(market)

    async def _safe_forecast(
        self, session: AsyncSession, *, market: str, timeframe: Timeframe
    ) -> Forecast | None:
        try:
            from app.decision_pipeline.candle_adapter import timeframe_to_interval

            return await self._forecasting.generate_forecast(  # type: ignore[union-attr]
                session,
                market=market,
                exchange="coindcx",
                interval=timeframe_to_interval(timeframe),
                horizon=ForecastHorizon.M15,
            )
        except Exception:  # noqa: BLE001 - a forecast failure must never block the pipeline
            logger.warning("forecast_unavailable", extra={"market": market}, exc_info=True)
            return None

    async def _safe_ai_analysis(
        self,
        session: AsyncSession,
        *,
        account: DemoAccount,
        market: str,
        timeframe: Timeframe,
        signal: Signal,
        regime: MarketRegime,
        current_price: float,
        forecast: Forecast | None,
        as_of: datetime,
    ):
        from app.ai_advisory.config import AnalysisMode

        try:
            evidence = build_evidence(
                market=market,
                timeframe=timeframe,
                as_of=as_of,
                current_price=current_price,
                price_source="orchestrator-candle-close",
                regime=regime,
                regime_timestamp=as_of,
                strategy_signals=[signal],
                forecast=_forecast_to_evidence(forecast, as_of=as_of),
                portfolio=await self._portfolio_evidence(session, account, as_of=as_of),
                risk_context=self._risk_context_evidence(as_of=as_of),
            )
            return await self._ai_engine.analyze(evidence, mode=AnalysisMode.TRADE_SETUP)  # type: ignore[union-attr]
        except (
            Exception
        ):  # noqa: BLE001 - matches the LLM-failure policy: no new AI-dependent trade
            logger.warning("ai_advisory_unavailable", extra={"market": market}, exc_info=True)
            return None

    async def _portfolio_evidence(
        self, session: AsyncSession, account: DemoAccount, *, as_of: datetime
    ) -> PortfolioEvidence:
        wallet = await self._demo.get_wallet_state(session, account)
        exposure_fraction = 0.0
        if wallet.portfolio_value > 0:
            deployed = wallet.portfolio_value - wallet.available_balance
            exposure_fraction = max(0.0, min(1.0, float(deployed / wallet.portfolio_value)))
        return PortfolioEvidence(
            current_exposure_fraction=exposure_fraction,
            available_capital=float(wallet.available_balance),
            open_positions=(),
            freshness=EvidenceFreshness(
                timestamp=as_of, source="demo-account-wallet", max_age_seconds=60
            ),
        )

    def _risk_context_evidence(self, *, as_of: datetime) -> RiskContextEvidence:
        state = self._risk_engine.state
        cfg = self._risk_engine.config
        daily_loss_breached = bool(
            cfg.max_daily_loss > 0 and -state.loss_limits.realized_pnl_today >= cfg.max_daily_loss
        )
        return RiskContextEvidence(
            max_position_fraction=cfg.max_single_asset_exposure_pct,
            daily_loss_limit_breached=daily_loss_breached,
            kill_switch_active=bool(state.kill_switch.enabled or state.emergency_stop.active),
            freshness=EvidenceFreshness(timestamp=as_of, source="risk-engine", max_age_seconds=60),
        )

    async def _build_risk_context(
        self,
        *,
        signal: Signal,
        position: PositionState,
        current_price: float,
        as_of: datetime,
        evidence_agreement_score: float,
    ) -> RiskDecisionContext:
        return RiskDecisionContext(
            as_of=as_of,
            strategy_id=signal.strategy_id,
            signal=signal,
            position=position,
            current_price=current_price,
            spread_pct=await self._spread_pct(signal.market, current_price),
            evidence_agreement_score=evidence_agreement_score,
            market_data_timestamp=as_of,
            strategy_signal_timestamp=signal.timestamp,
            portfolio_state_timestamp=as_of,
        )

    async def _spread_pct(self, market: str, current_price: float) -> float | None:
        """Real bid/ask spread when a market client is available; otherwise
        a documented, conservative placeholder rather than an outright data
        -quality rejection — same pattern as `app/execution/fees.py`'s
        placeholder fee rate (`DECISIONS.md` ADR-016)."""
        if self._market_client is not None:
            try:
                order_book = await self._market_client.get_order_book(market)
                if order_book.bids and order_book.asks:
                    best_bid = float(order_book.bids[0].price)
                    best_ask = float(order_book.asks[0].price)
                    if best_bid > 0 and best_ask >= best_bid:
                        mid = (best_bid + best_ask) / 2
                        return ((best_ask - best_bid) / mid) * 100 if mid > 0 else None
            except Exception:  # noqa: BLE001 - fall back to the placeholder below
                logger.warning("order_book_unavailable", extra={"market": market}, exc_info=True)
        return _PLACEHOLDER_SPREAD_PCT

    async def _execute(
        self,
        session: AsyncSession,
        *,
        user: User,
        account: DemoAccount,
        market: str,
        timeframe: Timeframe,
        strategy_id: str,
        signal: Signal,
        forecast: Forecast | None,
        ai_decision_ctx,
        policy_outcome,
        risk_decision: RiskEngineDecision,
        as_of: datetime,
    ) -> TradeDecision:
        outcome = (
            DecisionOutcome.RISK_APPROVED_EXECUTED
            if risk_decision.status is RiskStatus.APPROVED
            else DecisionOutcome.RISK_REDUCED_EXECUTED
        )
        side = DemoOrderSide.BUY if signal.action is SignalAction.BUY else DemoOrderSide.SELL
        quantity = Decimal(str(round(risk_decision.approved_quantity, 8)))

        if quantity <= 0:
            return TradeDecision(
                as_of=as_of,
                market=market,
                timeframe=timeframe,
                strategy_id=strategy_id,
                strategy_signal=signal,
                forecast=forecast,
                ai_decision=ai_decision_ctx,
                policy_outcome=policy_outcome,
                risk_decision=risk_decision,
                outcome=DecisionOutcome.RISK_REJECTED,
                reason="risk-approved quantity rounds to zero",
            )

        try:
            entry_outcome = await self._demo.place_order(
                session,
                user,
                account.id,
                symbol=market,
                side=side,
                order_type=OrderType.MARKET,
                quantity=quantity,
                strategy_id=strategy_id,
                signal_id=signal.signal_id,
            )
        except (
            Exception
        ) as exc:  # noqa: BLE001 - execution failures are a decision outcome, not a crash
            logger.warning("demo_order_failed", extra={"market": market}, exc_info=True)
            return TradeDecision(
                as_of=as_of,
                market=market,
                timeframe=timeframe,
                strategy_id=strategy_id,
                strategy_signal=signal,
                forecast=forecast,
                ai_decision=ai_decision_ctx,
                policy_outcome=policy_outcome,
                risk_decision=risk_decision,
                outcome=DecisionOutcome.EXECUTION_FAILED,
                reason=f"demo order placement failed: {exc}",
            )

        filled = entry_outcome.order.filled_quantity
        if (
            side is DemoOrderSide.BUY
            and filled > 0
            and (risk_decision.stop_loss is not None or risk_decision.take_profit is not None)
        ):
            await self._place_exit_brackets(
                session,
                user=user,
                account=account,
                market=market,
                strategy_id=strategy_id,
                signal=signal,
                filled_quantity=filled,
                stop_loss=risk_decision.stop_loss,
                take_profit=risk_decision.take_profit,
            )

        return TradeDecision(
            as_of=as_of,
            market=market,
            timeframe=timeframe,
            strategy_id=strategy_id,
            strategy_signal=signal,
            forecast=forecast,
            ai_decision=ai_decision_ctx,
            policy_outcome=policy_outcome,
            risk_decision=risk_decision,
            outcome=outcome,
            reason=risk_decision.reason,
            order_id=entry_outcome.order.order_id,
            filled_quantity=float(filled),
        )

    async def _place_exit_brackets(
        self,
        session: AsyncSession,
        *,
        user: User,
        account: DemoAccount,
        market: str,
        strategy_id: str,
        signal: Signal,
        filled_quantity: Decimal,
        stop_loss: float | None,
        take_profit: float | None,
    ) -> None:
        """Deterministic, non-LLM-dependent exit orders — matches the task
        requirement that stop-loss/take-profit enforcement never depends on
        the LLM. Best-effort: a bracket-order failure is logged but does not
        undo the already-filled entry, matching the existing
        `evaluate_open_orders` pattern where exits are re-attempted on the
        next poll rather than treated as fatal."""
        if stop_loss is not None:
            try:
                await self._demo.place_order(
                    session,
                    user,
                    account.id,
                    symbol=market,
                    side=DemoOrderSide.SELL,
                    order_type=OrderType.STOP_LOSS,
                    quantity=filled_quantity,
                    stop_price=Decimal(str(stop_loss)),
                    strategy_id=strategy_id,
                    signal_id=signal.signal_id,
                )
            except Exception:  # noqa: BLE001
                logger.warning("stop_loss_bracket_failed", extra={"market": market}, exc_info=True)
        if take_profit is not None:
            try:
                await self._demo.place_order(
                    session,
                    user,
                    account.id,
                    symbol=market,
                    side=DemoOrderSide.SELL,
                    order_type=OrderType.TAKE_PROFIT,
                    quantity=filled_quantity,
                    stop_price=Decimal(str(take_profit)),
                    strategy_id=strategy_id,
                    signal_id=signal.signal_id,
                )
            except Exception:  # noqa: BLE001
                logger.warning(
                    "take_profit_bracket_failed", extra={"market": market}, exc_info=True
                )

    async def _persist(
        self, session: AsyncSession, *, account: DemoAccount, decision: TradeDecision
    ) -> None:
        await demo_repo.record_execution_event(
            session,
            account_id=account.id,
            event_type="decision_pipeline_evaluated",
            payload=decision.to_audit_payload(),
        )
        await session.commit()


def _forecast_to_evidence(forecast: Forecast | None, *, as_of: datetime):
    if (
        forecast is None
        or forecast.status is not ForecastStatus.SUCCESS
        or forecast.direction is None
    ):
        return None
    from app.ai_advisory.evidence import EvidenceFreshness, ForecastEvidence

    direction = _FORECAST_DIRECTION_TO_SIGNAL_ACTION.get(forecast.direction, SignalAction.HOLD)
    return ForecastEvidence(
        expected_return_pct=forecast.expected_return_pct or 0.0,
        direction=direction,
        uncertainty=forecast.uncertainty_score if forecast.uncertainty_score is not None else 1.0,
        horizon_seconds=_FORECAST_HORIZON_SECONDS.get(forecast.horizon, 15 * 60),
        freshness=EvidenceFreshness(
            timestamp=forecast.generated_at, source="forecasting-service", max_age_seconds=300
        ),
    )
