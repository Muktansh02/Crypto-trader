"""Builds the `on_bar` hook (`app.backtesting.replay.OnBarHook`) for one
ablation variant, wiring together exactly the components that variant adds
— never more, never less (task spec §"Ablation Studies"):

  A_BASELINE              — a `baselines.py` strategy only (no Strategy
                             Engine reference strategy, no forecast, no LLM,
                             no full Risk Engine)
  B_STRATEGY               — a real Strategy Engine `IStrategy` only
  C_STRATEGY_FORECAST      — B, wrapped in `ForecastAwareStrategy`
  D_STRATEGY_LLM           — B, with AI Advisory combined via `DecisionPolicy`
  E_STRATEGY_FORECAST_LLM  — C + D together
  F_FULL_RISK_CONTROLLED   — E, with the full `RiskEngine` sizing/vetoing
                             every order instead of only `BasicDemoRiskGate`

Every variant still runs through `BasicDemoRiskGate` inside
`DemoExecutionEngine.submit_order` regardless (defense in depth — a gate
can only ever shrink/veto further, never re-expand what variant F already
approved), and every variant is driven by the *same* `MarketReplayEngine`/
`DemoExecutionEngine` fee/slippage/spread/liquidity machinery real Demo
Trading and Backtesting use — no separate "research execution model".

No look-ahead: every value read here comes from `replay_engine.window()`
(candles up to and including the current bar only) or from state built from
prior bars — never from `replay_engine.candles` directly.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.ai_advisory.config import AnalysisMode
from app.ai_advisory.decision import DecisionStatus
from app.ai_advisory.engine import LLMIntelligenceEngine
from app.ai_advisory.policy import DecisionPolicy, DefaultDecisionPolicy
from app.backtesting.replay import MarketReplayEngine, OnBarHook, ReplayState
from app.domain.market import Candle as DomainCandle
from app.domain.position import PositionSide, PositionState
from app.domain.risk import RiskStatus
from app.domain.signal import SignalAction
from app.domain.trading import Order, OrderSide, OrderType, Position
from app.forecasting.interface import ForecastModel
from app.forecasting.registry import get_default_registry
from app.forecasting.schema import ForecastHorizon
from app.forecasting.trading_evaluation import ForecastAwareStrategy
from app.research import llm_replay
from app.research.baselines import BASELINE_STRATEGIES
from app.research.config import ExperimentConfig, ExperimentVariant
from app.research.risk_adapter import build_risk_engine, evaluate_signal
from app.risk.pipeline import RiskEngine
from app.strategies.base import IStrategy, StrategyContext, build_config
from app.strategies.market_types import MarketDataWindow, Timeframe
from app.strategies.market_types import utcnow as strategy_utcnow
from app.strategies.registry import default_registry

# Variants that consult the AI Advisory layer at all.
_LLM_VARIANTS = frozenset(
    {
        ExperimentVariant.D_STRATEGY_LLM,
        ExperimentVariant.E_STRATEGY_FORECAST_LLM,
        ExperimentVariant.F_FULL_RISK_CONTROLLED,
    }
)
# Variants that wrap the strategy in ForecastAwareStrategy.
_FORECAST_VARIANTS = frozenset(
    {
        ExperimentVariant.C_STRATEGY_FORECAST,
        ExperimentVariant.E_STRATEGY_FORECAST_LLM,
        ExperimentVariant.F_FULL_RISK_CONTROLLED,
    }
)


def resolve_strategy_class(strategy_id: str) -> type[IStrategy]:
    if strategy_id in BASELINE_STRATEGIES:
        return BASELINE_STRATEGIES[strategy_id]
    return default_registry().get(strategy_id)


def build_strategy(config: ExperimentConfig, *, variant: ExperimentVariant) -> IStrategy:
    """Constructs the (optionally forecast-wrapped) strategy instance for
    one variant. Variant A always uses the configured baseline strategy
    (`config.strategy.strategy_id` when it names a `baselines.py` entry, or
    the first configured `baseline_kinds` entry otherwise); B-F use
    `config.strategy`."""
    if variant is ExperimentVariant.A_BASELINE:
        strategy_id = config.strategy.strategy_id
        if strategy_id not in BASELINE_STRATEGIES:
            strategy_id = f"baseline-{config.baseline_kinds[0].value.lower().replace('_', '-')}"
        strategy_cls = resolve_strategy_class(strategy_id)
        params = config.strategy.parameters if config.strategy.strategy_id == strategy_id else {}
    else:
        strategy_cls = resolve_strategy_class(config.strategy.strategy_id)
        params = config.strategy.parameters

    strategy_config = build_config(
        strategy_cls.parameter_specs(),
        strategy_id=strategy_cls.STRATEGY_ID,
        strategy_version="research-v1",
        overrides=params,
        now=strategy_utcnow(),
    )
    strategy: IStrategy = strategy_cls(strategy_config)

    if variant in _FORECAST_VARIANTS:
        model: ForecastModel = get_default_registry().get(config.forecast.model_id)
        horizon = _horizon_for_timeframe(strategy.required_timeframes[0])
        strategy = ForecastAwareStrategy(
            strategy,
            model,
            horizon=horizon,
            require_direction_agreement=config.forecast.require_direction_agreement,
        )

    # `ForecastAwareStrategy.initialize()` (see its own definition)
    # initializes both itself and the inner strategy it wraps, so this
    # must run on whichever object (wrapped or not) this function is about
    # to return — calling it on the pre-wrap inner strategy alone would
    # leave the wrapper's own `_initialized` flag (and the forecast
    # model's own initialize()) never set.
    strategy.initialize()
    return strategy


def _horizon_for_timeframe(timeframe: Timeframe) -> ForecastHorizon:
    """`ForecastHorizon` (`app.forecasting.schema`) and `Timeframe`
    (`app.strategies.market_types`) are two independently-defined string
    enums that happen to share most values (5m/15m/1h/4h/1d) — map by value,
    falling back to H1 for a timeframe `ForecastHorizon` has no equivalent
    for (only `Timeframe.M1`)."""
    try:
        return ForecastHorizon(timeframe.value)
    except ValueError:
        return ForecastHorizon.H1


def _position_state_from(
    position: Position, symbol: str, portfolio_value: Decimal
) -> PositionState:
    quantity = float(position.quantity)
    side = PositionSide.LONG if quantity > 0 else PositionSide.FLAT
    allocated_fraction = 0.0
    if portfolio_value > 0 and quantity > 0 and position.average_entry_price:
        allocated_fraction = min(
            1.0, float((position.quantity * position.average_entry_price) / portfolio_value)
        )
    return PositionState(
        market=symbol,
        side=side,
        quantity=quantity,
        average_entry_price=(float(position.average_entry_price) if quantity > 0 else None),
        allocated_fraction=allocated_fraction,
    )


@dataclass
class PipelineComponents:
    config: ExperimentConfig
    variant: ExperimentVariant
    strategy: IStrategy
    timeframe: Timeframe
    llm_engine: LLMIntelligenceEngine | None = None
    llm_mode: AnalysisMode = AnalysisMode.REALTIME_LIGHT
    policy: DecisionPolicy | None = None
    risk_engine: RiskEngine | None = None
    # Task spec §"Cost Analysis": mutable out-parameter the caller (usually
    # `ablation.py`) supplies when it wants a per-bar LLM spend total for
    # this variant's run — appended to, never read, from inside `on_bar`.
    # `None` (the default) means "don't bother tracking" for callers that
    # don't need it (walk-forward/sensitivity/overfitting sweeps).
    llm_cost_accumulator: list[float] | None = None


def build_pipeline_components(
    config: ExperimentConfig,
    *,
    variant: ExperimentVariant,
    llm_cost_accumulator: list[float] | None = None,
) -> PipelineComponents:
    strategy = build_strategy(config, variant=variant)
    timeframe = strategy.required_timeframes[0]

    llm_engine = None
    policy: DecisionPolicy | None = None
    if variant in _LLM_VARIANTS:
        llm_engine = llm_replay.build_engine(config.llm)
        policy = DefaultDecisionPolicy()

    risk_engine = None
    if variant is ExperimentVariant.F_FULL_RISK_CONTROLLED:
        risk_engine = build_risk_engine(
            config.risk, total_capital=float(config.initial_capital), now=config.start
        )

    return PipelineComponents(
        config=config,
        variant=variant,
        strategy=strategy,
        timeframe=timeframe,
        llm_engine=llm_engine,
        llm_mode=AnalysisMode(config.llm.mode),
        policy=policy,
        risk_engine=risk_engine,
        llm_cost_accumulator=llm_cost_accumulator,
    )


def build_on_bar(components: PipelineComponents) -> OnBarHook:
    """Returns a closure conforming to `OnBarHook` — see module docstring."""

    def on_bar(
        replay_engine: MarketReplayEngine, state: ReplayState, bar: DomainCandle
    ) -> list[Order] | None:
        from app.forecasting.market_data_adapter import to_market_data_window

        window_candles = replay_engine.window()
        # `as_of` is deliberately left to resolve automatically from the
        # last candle's own close_time (falling back to open_time+interval
        # when a domain Candle's close_time is unset — see
        # `to_strategy_candle`) rather than reading `bar.close_time`
        # directly: the domain `Candle.close_time` field is optional and
        # not always populated by every candle source, and `window.as_of`
        # is the one value the rest of this hook can always trust to be
        # both non-null and consistent with what look-ahead validation
        # actually checked against.
        window: MarketDataWindow = to_market_data_window(window_candles)
        if len(window.candles) < components.strategy.min_history_candles:
            return None
        as_of = window.as_of

        position = state.position_for(replay_engine.symbol)
        snapshot = state.ledger.snapshot(
            positions=list(state.positions.values()),
            current_prices={replay_engine.symbol: bar.close},
        )
        portfolio_value = snapshot.portfolio_value
        position_state = _position_state_from(position, replay_engine.symbol, portfolio_value)

        if components.risk_engine is not None:
            # Mark-to-market on *every* bar this strategy is evaluated on
            # (not only bars that end up submitting an order) — the
            # drawdown circuit breaker must see equity fluctuations that
            # happen while a position is simply being held, not just at
            # the next trade event.
            components.risk_engine.update_equity(float(portfolio_value), at=as_of)

        strategy_config = components.strategy.config
        context = StrategyContext(
            as_of=as_of,
            primary_market=replay_engine.symbol,
            windows={components.timeframe: window},
            position=position_state,
            config=strategy_config,
        )
        signal = components.strategy.on_market_data(context)
        features = components.strategy.calculate_features(window)

        final_action = signal.action
        evidence_agreement_score: float | None = None

        if components.llm_engine is not None and components.policy is not None:
            evidence = llm_replay.build_evidence_for_bar(
                signal=signal,
                features=features,
                position=position_state,
                as_of=as_of,
                regime=signal.regime,
                portfolio_value=float(portfolio_value),
                available_capital=float(snapshot.available_balance),
                current_exposure_fraction=position_state.allocated_fraction,
                max_position_fraction=float(components.config.risk.max_position_size_pct) / 100.0,
            )
            decision_ctx = llm_replay.get_cached_or_analyze(
                components.llm_engine, evidence, mode=components.llm_mode
            )
            if components.llm_cost_accumulator is not None:
                components.llm_cost_accumulator.append(decision_ctx.estimated_cost_usd)
            llm_decision = (
                decision_ctx.decision if decision_ctx.status is DecisionStatus.VALID else None
            )
            policy_outcome = components.policy.combine(evidence, llm_decision)
            final_action = policy_outcome.suggested_action
            evidence_agreement_score = policy_outcome.agreement.score

        if final_action == SignalAction.HOLD:
            return None

        ctx = replay_engine._context_for_bar(
            bar
        )  # noqa: SLF001 - documented seam, see test_replay_engine.py

        if final_action == SignalAction.BUY:
            if not position_state.can_buy():
                return None
            side = OrderSide.BUY
            available_cash = snapshot.available_balance
            max_position_fraction = min(
                Decimal(1), components.config.risk.max_position_size_pct / Decimal(100)
            )
            # `available_cash` is reserved for a BUY at the current bar's
            # ask (spread only) — the fee and any slippage on top of that
            # are charged at fill time, on top of the reservation, not
            # covered by it. Requesting exactly 100% of available cash
            # therefore reliably raises `InsufficientBalanceError` the
            # moment any fee/slippage is configured (a pre-existing
            # characteristic of `DemoExecutionEngine`'s reservation model,
            # not something to work around there — see ADR-018). Leave a
            # conservative cushion sized to the configured slippage rate
            # plus a fixed buffer for fees/spread.
            cushion = max(Decimal("0.01"), components.config.slippage.slippage_pct * Decimal(4))
            desired_capital = available_cash * max_position_fraction * (Decimal(1) - cushion)
        elif final_action in (SignalAction.SELL, SignalAction.CLOSE):
            if not position_state.can_sell():
                return None
            side = OrderSide.SELL
            desired_capital = position.quantity * bar.close
        else:
            return None

        current_price = bar.close
        if current_price <= 0 or desired_capital <= 0:
            return None

        if components.risk_engine is not None:
            atr_value = features.latest("atr") if features.is_ready("atr") else None
            sizing = evaluate_signal(
                components.risk_engine,
                signal=signal,
                position=position_state,
                current_price=float(current_price),
                entry_price=position_state.average_entry_price,
                available_capital=float(desired_capital),
                as_of=as_of,
                atr_pct=(atr_value if isinstance(atr_value, float) else None),
                spread_pct=float(replay_engine.synthetic_spread_pct),
                evidence_agreement_score=evidence_agreement_score,
            )
            if sizing.status is RiskStatus.REJECTED or sizing.approved_quantity <= 0:
                return None
            quantity = Decimal(str(sizing.approved_quantity))
            if side is OrderSide.SELL:
                quantity = min(quantity, position.quantity)
        elif side is OrderSide.SELL:
            quantity = position.quantity
        else:
            quantity = desired_capital / current_price

        if quantity <= 0:
            return None

        order = replay_engine.engine.create_order(
            account_id=state.account_id,
            symbol=replay_engine.symbol,
            side=side,
            order_type=OrderType.MARKET,
            quantity=quantity,
            strategy_id=signal.strategy_id,
            signal_id=signal.signal_id,
        )
        outcome = replay_engine.engine.submit_order(
            order,
            ledger=state.ledger,
            position=position,
            ctx=ctx,
            limits=replay_engine.limits,
            open_position_count=(1 if position.quantity > 0 else 0),
        )
        state.fills.extend(outcome.fills)
        state.journal.extend(outcome.journal_entries)

        if components.risk_engine is not None:
            # Refresh equity again post-fill (more precise than the
            # pre-trade mark-to-market above, now that this bar's order has
            # actually settled) before recording any exits.
            equity = float(
                state.ledger.snapshot(
                    positions=list(state.positions.values()),
                    current_prices={replay_engine.symbol: bar.close},
                ).portfolio_value
            )
            components.risk_engine.update_equity(equity, at=as_of)
            for entry in outcome.journal_entries:
                # This pipeline only ever submits MARKET orders (no
                # STOP_LOSS/TAKE_PROFIT/TRAILING_STOP order types are
                # constructed here), so a closed position was always an
                # explicit strategy-driven exit, never a stop trigger.
                components.risk_engine.record_exit(
                    market=entry.symbol,
                    strategy_id=entry.strategy_id or signal.strategy_id,
                    exit_notional=float(entry.quantity * entry.exit_price),
                    realized_pnl=float(entry.net_pnl),
                    at=entry.closed_at,
                    was_stop_loss=False,
                )

        return [outcome.order] if not outcome.order.is_terminal else []

    return on_bar
