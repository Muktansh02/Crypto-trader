"""`DemoExecutionEngine` — the only fully-implemented execution engine in
this phase (task spec: "The demo engine must be fully implemented.
LiveExecutionEngine must remain disabled/stubbed."). See `live_engine.py`
for the disabled counterpart and `tests/security/test_no_live_execution.py`
for the proof this engine can never reach a real exchange order endpoint:
it has no reference to any `ExchangeProvider`/HTTP client at all, only pure
in-memory simulation primitives (`market_simulator.py`, `stops.py`,
`fees.py`, `slippage.py`) plus the `VirtualLedger`/`Position` accounting
objects from `app/portfolio/`.

Concurrency: every public method here is a pure, synchronous state
transformation over the `VirtualLedger`/`Position`/`Order` objects the
caller passes in — no shared mutable module state. The caller (the demo
account service) is responsible for the DB transaction boundary that makes
"two fills cannot corrupt the same portfolio" true (row-level locking /
`SELECT ... FOR UPDATE`-equivalent per account, or SQLite's default
serialized writer — see `app/services/demo_account_service.py`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.domain.market import Candle, OrderBook
from app.domain.trading import (
    Fill,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    TradeJournalEntry,
    TrailingStopConfig,
    utcnow,
)
from app.events.bus import EventBus
from app.events.events import OrderCancelledEvent, OrderCreatedEvent, OrderFilledEvent
from app.execution.fees import FeeModel
from app.execution.interface import ExecutionEngine
from app.execution.latency import LatencyModel
from app.execution.market_simulator import (
    DEFAULT_SYNTHETIC_PARTICIPATION_RATE,
    DEFAULT_SYNTHETIC_TIERS,
    FillLeg,
    LiquidityLevel,
    QuoteContext,
    order_book_levels,
    simulate_market_order,
    synthetic_levels_from_candle,
    volume_weighted_average_price,
    walk_book,
)
from app.execution.market_simulator import evaluate_limit_crossing_bar as _limit_crossing_bar
from app.execution.market_simulator import evaluate_limit_crossing_tick as _limit_crossing_tick
from app.execution.slippage import FixedPercentageSlippageModel, SlippageModel
from app.execution.state_machine import transition
from app.execution.stops import (
    advance_trailing_stop,
    is_stop_loss_triggered,
    is_stop_loss_triggered_by_bar,
    is_take_profit_triggered,
    is_take_profit_triggered_by_bar,
)
from app.portfolio.ledger import VirtualLedger
from app.portfolio.pnl import gross_pnl, net_pnl
from app.portfolio.position_engine import increase_position, reduce_position
from app.risk.interface import RiskCheckContext, RiskDecision, RiskGate, RiskVerdict
from app.strategies.interface import IStrategy  # noqa: F401 - re-exported for callers' type hints


@dataclass
class RiskLimits:
    max_position_size_pct: Decimal = Decimal("20")
    max_open_positions: int = 10
    max_capital_deployed_pct: Decimal = Decimal("100")


@dataclass
class ExecutionContext:
    exchange: str
    quote: QuoteContext
    order_book: OrderBook | None = None
    current_bar: Candle | None = None
    is_bar_driven: bool = False
    recent_volatility_pct: Decimal | None = None
    typical_liquidity: Decimal | None = None
    synthetic_participation_rate: Decimal = DEFAULT_SYNTHETIC_PARTICIPATION_RATE
    synthetic_tiers: int = DEFAULT_SYNTHETIC_TIERS


@dataclass
class ExecutionOutcome:
    order: Order
    fills: list[Fill] = field(default_factory=list)
    risk_decision: RiskDecision | None = None
    journal_entries: list[TradeJournalEntry] = field(default_factory=list)


class DemoExecutionEngine(ExecutionEngine):
    def __init__(
        self,
        *,
        fee_model: FeeModel | None = None,
        slippage_model: SlippageModel | None = None,
        latency_model: LatencyModel | None = None,
        risk_gate: RiskGate | None = None,
        event_bus: EventBus | None = None,
    ):
        self.fee_model = fee_model or FeeModel()
        self.slippage_model = slippage_model or FixedPercentageSlippageModel()
        self.latency_model = latency_model or LatencyModel()
        self.risk_gate = risk_gate
        self.event_bus = event_bus

    @property
    def mode(self) -> str:
        return "demo"

    # --- order creation -----------------------------------------------

    def create_order(
        self,
        *,
        account_id: str,
        symbol: str,
        side: OrderSide,
        order_type: OrderType,
        quantity: Decimal,
        price: Decimal | None = None,
        stop_price: Decimal | None = None,
        trailing_stop: TrailingStopConfig | None = None,
        strategy_id: str | None = None,
        signal_id: str | None = None,
    ) -> Order:
        return Order(
            account_id=account_id,
            symbol=symbol,
            side=side,
            order_type=order_type,
            requested_quantity=quantity,
            price=price,
            stop_price=stop_price,
            trailing_stop=trailing_stop,
            strategy_id=strategy_id,
            signal_id=signal_id,
        )

    # --- submission ------------------------------------------------------

    def submit_order(
        self,
        order: Order,
        *,
        ledger: VirtualLedger,
        position: Position,
        ctx: ExecutionContext,
        limits: RiskLimits,
        open_position_count: int,
    ) -> ExecutionOutcome:
        if order.status != OrderStatus.CREATED:
            raise ValueError("submit_order requires an order in CREATED state")

        gate = self.risk_gate
        if gate is not None:
            decision = gate.evaluate(
                self._risk_context(order, ledger, position, ctx, limits, open_position_count)
            )
        else:
            decision = RiskDecision(
                verdict=RiskVerdict.APPROVED,
                reason="no risk gate configured",
                allowed_quantity=order.requested_quantity,
            )
        order.risk_decision_id = decision.decision_id

        transition(order, OrderStatus.SUBMITTED)

        if decision.verdict == RiskVerdict.REJECTED:
            transition(order, OrderStatus.REJECTED)
            order.execution_reason = decision.reason
            self._publish(OrderCreatedEvent(order=order))
            return ExecutionOutcome(order=order, risk_decision=decision)

        if decision.verdict == RiskVerdict.REDUCED and decision.allowed_quantity is not None:
            original = order.requested_quantity
            order.requested_quantity = decision.allowed_quantity
            order.execution_reason = (
                f"risk-reduced from {original} to {order.requested_quantity}: {decision.reason}"
            )

        transition(order, OrderStatus.OPEN)
        order.submitted_at = utcnow()
        self._publish(OrderCreatedEvent(order=order))
        self._reserve_for_open_order(order, ledger, ctx)

        outcome = self._attempt_initial_fill(order, position=position, ledger=ledger, ctx=ctx)
        outcome.risk_decision = decision
        return outcome

    def _attempt_initial_fill(
        self, order: Order, *, position: Position, ledger: VirtualLedger, ctx: ExecutionContext
    ) -> ExecutionOutcome:
        if order.order_type == OrderType.MARKET:
            return self._fill(order, position=position, ledger=ledger, ctx=ctx, is_maker=False)
        if order.order_type == OrderType.LIMIT:
            forced_price = self._evaluate_limit_at(order.side, order.price, ctx)
            if forced_price is None:
                return ExecutionOutcome(order=order)
            return self._fill(
                order,
                position=position,
                ledger=ledger,
                ctx=ctx,
                is_maker=False,
                forced_price=forced_price,
            )
        # STOP_LOSS / TAKE_PROFIT / STOP_LIMIT / TRAILING_STOP: stays OPEN,
        # untriggered, until a subsequent evaluate() call.
        return ExecutionOutcome(order=order)

    # --- ongoing evaluation (conditional triggers + partial-fill retry) --

    def evaluate(
        self, order: Order, *, position: Position, ledger: VirtualLedger, ctx: ExecutionContext
    ) -> ExecutionOutcome:
        """Called once per market-data tick/bar for every non-terminal open
        order belonging to a symbol that just updated. Handles: retrying an
        unfilled/partially-filled LIMIT order, topping up a partially-filled
        MARKET order against fresh liquidity, and checking/triggering
        STOP_LOSS/TAKE_PROFIT/STOP_LIMIT/TRAILING_STOP orders."""
        if order.is_terminal or order.remaining_quantity <= 0:
            return ExecutionOutcome(order=order)

        if order.order_type == OrderType.MARKET:
            return self._fill(order, position=position, ledger=ledger, ctx=ctx, is_maker=False)

        if order.order_type == OrderType.LIMIT:
            forced_price = self._evaluate_limit_at(order.side, order.price, ctx)
            if forced_price is None:
                return ExecutionOutcome(order=order)
            return self._fill(
                order,
                position=position,
                ledger=ledger,
                ctx=ctx,
                is_maker=True,
                forced_price=forced_price,
            )

        # Conditional order types.
        trigger_price = self._trigger_price(order, ctx)
        if trigger_price is None:
            return ExecutionOutcome(order=order)
        triggered = self._check_trigger(order, trigger_price, ctx)
        if not triggered:
            return ExecutionOutcome(order=order)

        if order.order_type == OrderType.STOP_LIMIT:
            forced_price = self._evaluate_limit_at(order.side, order.price, ctx)
            if forced_price is None:
                return ExecutionOutcome(order=order)  # triggered but not yet crossable at its limit
            return self._fill(
                order,
                position=position,
                ledger=ledger,
                ctx=ctx,
                is_maker=False,
                forced_price=forced_price,
            )

        return self._fill(order, position=position, ledger=ledger, ctx=ctx, is_maker=False)

    @staticmethod
    def _protected_position_side(order: Order) -> OrderSide:
        """STOP_LOSS/TAKE_PROFIT/STOP_LIMIT/TRAILING_STOP are always *exit*
        orders in this spot-only, long-only build (app/execution/stops.py
        module docstring) — `order.side` is the side of the closing order
        (SELL, to exit a long), which is the *opposite* of the position side
        the trigger math in `stops.py` expects (BUY == "this protects a
        long"). Inverting here once avoids every stop/take-profit/trailing
        check silently evaluating the wrong direction."""
        return OrderSide.SELL if order.side == OrderSide.BUY else OrderSide.BUY

    def _trigger_price(self, order: Order, ctx: ExecutionContext) -> Decimal | None:
        position_side = self._protected_position_side(order)
        if order.order_type == OrderType.TRAILING_STOP:
            if order.trailing_stop is None:
                return None
            current_price = self._last_price(ctx)
            if current_price is None:
                return order.trailing_stop.current_stop_price
            order.trailing_stop = advance_trailing_stop(
                order.trailing_stop, current_price, position_side
            )
            return order.trailing_stop.current_stop_price
        return order.stop_price

    def _check_trigger(self, order: Order, trigger_price: Decimal, ctx: ExecutionContext) -> bool:
        position_side = self._protected_position_side(order)
        if ctx.is_bar_driven and ctx.current_bar is not None:
            if order.order_type == OrderType.TAKE_PROFIT:
                return is_take_profit_triggered_by_bar(
                    position_side, trigger_price, ctx.current_bar
                )
            return is_stop_loss_triggered_by_bar(position_side, trigger_price, ctx.current_bar)
        current_price = self._last_price(ctx)
        if current_price is None:
            return False
        if order.order_type == OrderType.TAKE_PROFIT:
            return is_take_profit_triggered(position_side, trigger_price, current_price)
        return is_stop_loss_triggered(position_side, trigger_price, current_price)

    def _last_price(self, ctx: ExecutionContext) -> Decimal | None:
        if ctx.current_bar is not None:
            return ctx.current_bar.close
        return ctx.quote.mid

    # --- cancellation ------------------------------------------------------

    async def cancel_order(
        self, order: Order, *, reason: str = "", ledger: VirtualLedger | None = None, **_context
    ) -> Order:
        if ledger is not None:
            self._release_all_remaining_reservation(order, ledger)
        transition(order, OrderStatus.CANCELLED)
        order.cancelled_at = utcnow()
        order.execution_reason = reason or order.execution_reason
        self._publish(OrderCancelledEvent(order=order, reason=reason))
        return order

    def expire_order(self, order: Order, *, ledger: VirtualLedger) -> Order:
        self._release_all_remaining_reservation(order, ledger)
        transition(order, OrderStatus.EXPIRED)
        self._publish(OrderCancelledEvent(order=order, reason="expired"))
        return order

    # --- liquidity -----------------------------------------------------

    def _liquidity_for(
        self, ctx: ExecutionContext, side: OrderSide
    ) -> tuple[list[LiquidityLevel], str]:
        if ctx.order_book is not None:
            return order_book_levels(ctx.order_book, side), "orderbook"
        if ctx.current_bar is not None:
            return (
                synthetic_levels_from_candle(
                    ctx.current_bar,
                    side,
                    participation_rate=ctx.synthetic_participation_rate,
                    num_tiers=ctx.synthetic_tiers,
                ),
                "synthetic_candle_volume",
            )
        return [], "fallback_reference_price"

    def _evaluate_limit_at(
        self, side: OrderSide, limit_price: Decimal | None, ctx: ExecutionContext
    ) -> Decimal | None:
        if limit_price is None:
            return None
        if ctx.is_bar_driven and ctx.current_bar is not None:
            return _limit_crossing_bar(side=side, limit_price=limit_price, bar=ctx.current_bar)
        return _limit_crossing_tick(side=side, limit_price=limit_price, quote=ctx.quote)

    # --- fill execution --------------------------------------------------

    def _fill(
        self,
        order: Order,
        *,
        position: Position,
        ledger: VirtualLedger,
        ctx: ExecutionContext,
        is_maker: bool,
        forced_price: Decimal | None = None,
    ) -> ExecutionOutcome:
        if order.is_terminal:
            return ExecutionOutcome(order=order)
        remaining_target = order.remaining_quantity
        if remaining_target <= 0:
            return ExecutionOutcome(order=order)

        levels, liquidity_source = self._liquidity_for(ctx, order.side)
        slippage_cost = Decimal(0)

        if forced_price is not None:
            eligible = [
                lvl
                for lvl in levels
                if (order.side == OrderSide.BUY and lvl.price <= forced_price)
                or (order.side == OrderSide.SELL and lvl.price >= forced_price)
            ]
            if eligible:
                legs, filled_qty = walk_book(eligible, remaining_target)
            else:
                legs = [FillLeg(price=forced_price, quantity=remaining_target)]
                filled_qty = remaining_target
                liquidity_source = "fallback_reference_price" if not levels else liquidity_source
            avg_price = volume_weighted_average_price(legs)
        else:
            result = simulate_market_order(
                side=order.side,
                requested_quantity=remaining_target,
                quote=ctx.quote,
                levels=levels or None,
                liquidity_source=liquidity_source,
                slippage_model=self.slippage_model,
                recent_volatility_pct=ctx.recent_volatility_pct,
                typical_liquidity=ctx.typical_liquidity,
            )
            filled_qty = result.filled_quantity
            avg_price = result.average_price
            slippage_cost = result.slippage_cost
            liquidity_source = result.liquidity_source

        if filled_qty <= 0 or avg_price is None:
            return ExecutionOutcome(order=order)

        self._release_reservation(order, ledger, ctx, filled_quantity=filled_qty)
        fill, journal_entries = self._record_fill(
            order,
            position,
            ledger,
            quantity=filled_qty,
            price=avg_price,
            is_maker=is_maker,
            quote=ctx.quote,
            liquidity_source=liquidity_source,
            slippage_cost=slippage_cost,
            exchange=ctx.exchange,
        )

        previous_filled = order.filled_quantity
        new_filled = previous_filled + filled_qty
        if order.average_fill_price is None:
            order.average_fill_price = fill.price
        else:
            order.average_fill_price = (
                (order.average_fill_price * previous_filled) + (fill.price * filled_qty)
            ) / new_filled
        order.filled_quantity = new_filled
        order.fees += fill.fee
        order.slippage_cost += fill.slippage
        if order.filled_at is None:
            order.filled_at = fill.executed_at

        if order.filled_quantity >= order.requested_quantity:
            transition(order, OrderStatus.FILLED)
        else:
            transition(order, OrderStatus.PARTIALLY_FILLED)

        self._publish(OrderFilledEvent(order=order, fill=fill))
        return ExecutionOutcome(order=order, fills=[fill], journal_entries=journal_entries)

    def _record_fill(
        self,
        order: Order,
        position: Position,
        ledger: VirtualLedger,
        *,
        quantity: Decimal,
        price: Decimal,
        is_maker: bool,
        quote: QuoteContext,
        liquidity_source: str,
        slippage_cost: Decimal,
        exchange: str,
    ) -> tuple[Fill, list[TradeJournalEntry]]:
        notional = quantity * price
        fee = self.fee_model.compute_fee(
            exchange=exchange,
            symbol=order.symbol,
            notional=notional,
            is_maker=is_maker,
            account_id=order.account_id,
            strategy_id=order.strategy_id,
        )
        fill = Fill(
            order_id=order.order_id,
            account_id=order.account_id,
            symbol=order.symbol,
            side=order.side,
            quantity=quantity,
            price=price,
            fee=fee,
            slippage=slippage_cost,
            bid=quote.bid,
            ask=quote.ask,
            mid=quote.mid,
            spread=quote.spread,
            spread_pct=quote.spread_pct,
            liquidity_source=liquidity_source,
            latency_ms=self.latency_model.sample_ms(),
        )

        journal_entries: list[TradeJournalEntry] = []
        if order.side == OrderSide.BUY:
            ledger.debit_cash(notional + fee)
            ledger.record_fee(fee)
            increase_position(position, fill)
        else:
            entry_price = position.average_entry_price
            opened_at = position.opened_at or fill.executed_at
            result = reduce_position(position, fill)
            ledger.credit_cash(notional - fee)
            ledger.record_fee(fee)
            ledger.record_realized_pnl(result.realized_pnl)

            gross = gross_pnl(
                side=OrderSide.BUY,
                entry_price=entry_price,
                exit_price=fill.price,
                quantity=quantity,
            )
            net = net_pnl(gross=gross, fees=fee, slippage=slippage_cost)
            journal_entries.append(
                TradeJournalEntry(
                    account_id=order.account_id,
                    symbol=order.symbol,
                    side=order.side,
                    order_type=order.order_type,
                    entry_price=entry_price,
                    exit_price=fill.price,
                    quantity=quantity,
                    gross_pnl=gross,
                    fees=fee,
                    slippage=slippage_cost,
                    net_pnl=net,
                    strategy_id=order.strategy_id,
                    signal_id=order.signal_id,
                    opened_at=opened_at,
                    closed_at=fill.executed_at,
                    reason="position_closed" if result.closed else "position_reduced",
                    execution_details={
                        "order_id": order.order_id,
                        "liquidity_source": liquidity_source,
                        "is_maker": is_maker,
                    },
                )
            )

        return fill, journal_entries

    # --- reservation (prevents double-spend across concurrently open orders) --

    def _estimate_price(self, order: Order, ctx: ExecutionContext) -> Decimal | None:
        if order.price is not None:
            return order.price
        if order.stop_price is not None:
            return order.stop_price
        if order.trailing_stop is not None:
            return order.trailing_stop.current_stop_price
        try:
            return ctx.quote.reference_price(order.side)
        except ValueError:
            return None

    def _reserve_for_open_order(
        self, order: Order, ledger: VirtualLedger, ctx: ExecutionContext
    ) -> None:
        remaining = order.remaining_quantity
        if remaining <= 0:
            return
        if order.side == OrderSide.BUY:
            est_price = self._estimate_price(order, ctx)
            if est_price is None:
                return
            ledger.lock_cash(remaining * est_price)
        else:
            ledger.lock_asset(order.symbol, remaining)

    def _release_reservation(
        self,
        order: Order,
        ledger: VirtualLedger,
        ctx: ExecutionContext,
        *,
        filled_quantity: Decimal,
    ) -> None:
        if filled_quantity <= 0:
            return
        if order.side == OrderSide.BUY:
            est_price = self._estimate_price(order, ctx)
            if est_price is None:
                return
            ledger.unlock_cash(filled_quantity * est_price)
        else:
            ledger.unlock_asset(order.symbol, filled_quantity)

    def _release_all_remaining_reservation(self, order: Order, ledger: VirtualLedger) -> None:
        remaining = order.remaining_quantity
        if remaining <= 0:
            return
        if order.side == OrderSide.BUY:
            est_price = (
                order.price
                or order.stop_price
                or (order.trailing_stop.current_stop_price if order.trailing_stop else None)
            )
            if est_price is None:
                return
            if ledger.locked_balance > 0:
                ledger.unlock_cash(min(remaining * est_price, ledger.locked_balance))
        else:
            locked = ledger.locked_asset_quantity(order.symbol)
            if locked > 0:
                ledger.unlock_asset(order.symbol, min(remaining, locked))

    # --- risk context builder --------------------------------------------

    def _risk_context(
        self,
        order: Order,
        ledger: VirtualLedger,
        position: Position,
        ctx: ExecutionContext,
        limits: RiskLimits,
        open_position_count: int,
    ) -> RiskCheckContext:
        est_price = self._estimate_price(order, ctx) or Decimal(0)
        current_price = self._last_price(ctx) or est_price
        portfolio_snapshot = ledger.snapshot(
            positions=[position] if position.is_open else [],
            current_prices={order.symbol: current_price} if current_price else {},
        )
        return RiskCheckContext(
            account_id=order.account_id,
            symbol=order.symbol,
            side=order.side.value,
            requested_quantity=order.requested_quantity,
            estimated_price=est_price,
            available_cash=ledger.available_balance,
            available_asset_quantity=position.quantity - ledger.locked_asset_quantity(order.symbol),
            portfolio_value=portfolio_snapshot.portfolio_value,
            current_position_value=(
                position.market_value(current_price) if position.is_open else Decimal(0)
            ),
            open_position_count=open_position_count,
            is_new_position=not position.is_open,
            max_position_size_pct=limits.max_position_size_pct,
            max_open_positions=limits.max_open_positions,
            max_capital_deployed_pct=limits.max_capital_deployed_pct,
        )

    # --- events ------------------------------------------------------------

    def _publish(self, event) -> None:
        if self.event_bus is not None:
            self.event_bus.publish(event)
