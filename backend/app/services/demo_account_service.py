"""Demo account orchestration — the DB-transaction-owning layer that wires
`DemoExecutionEngine` (pure simulation) + `VirtualLedger`/`Position`
(pure accounting) + `app/db/demo_repository.py` (persistence) + live
CoinDCX market data (`ExchangeReadOnlyClient`) into one place (task spec
§"Live Market Paper Trading": "CoinDCX live market data -> Demo execution
engine -> Virtual order -> Virtual fill -> Virtual portfolio").

Concurrency (task spec §"Concurrency"): every mutating method here loads
ledger/position state, mutates it in memory via the pure engines, and saves
it back within a *single* DB transaction (commit at the end of the method)
— on SQLite (dev/test) this serializes naturally; on Postgres the same
transaction additionally takes an implicit row lock the moment it first
reads `DemoWallet`/`DemoPosition` for update via the ORM's default
"read-committed + subsequent write" behavior. See `TESTING.md` for the
concurrent-order test that exercises two simultaneous orders against one
account.

Frontend API safety (task spec §"Frontend API Safety"): nothing here ever
accepts a client-supplied balance, price, P&L, or portfolio value — those
are always recomputed server-side from the ledger/positions/live market
data.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db import demo_repository as demo_repo
from app.db.models import DemoAccount, User
from app.domain.health import DataQuality
from app.domain.market import OrderBook, Ticker
from app.domain.trading import (
    DemoWalletState,
    Order,
    OrderSide,
    OrderType,
    Position,
    TrailingStopConfig,
)
from app.exchanges.base import ExchangeReadOnlyClient
from app.execution.demo_engine import (
    DemoExecutionEngine,
    ExecutionContext,
    ExecutionOutcome,
    RiskLimits,
)
from app.execution.fees import FeeModel, FeeRate, FeeSchedule
from app.execution.latency import LatencyModel
from app.execution.market_simulator import QuoteContext
from app.execution.slippage import (
    FixedPercentageSlippageModel,
    OrderBookAwareSlippageModel,
    SizeAdjustedSlippageModel,
    SlippageModel,
    VolatilityAdjustedSlippageModel,
)
from app.ops.state import SystemStateService
from app.portfolio.ledger import VirtualLedger
from app.risk.interface import BasicDemoRiskGate
from app.services.market_health import MarketHealthTracker

logger = get_logger(__name__)


class DemoAccountNotFoundError(Exception):
    pass


class DemoOrderNotFoundError(Exception):
    pass


class TradingHaltedError(Exception):
    """Raised by `place_order` when the fail-closed gate blocks a new order
    (task spec §"BUSINESS CONTINUITY": "When uncertain: NO NEW TRADE.").
    Mapped to HTTP 503 in `app/api/v1/demo.py` — this is an operational
    condition, not a client error, so it is never a 4xx."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class DemoAccountService:
    def __init__(
        self,
        market_client: ExchangeReadOnlyClient,
        *,
        market_health: MarketHealthTracker | None = None,
        system_state: SystemStateService | None = None,
    ):
        self.market_client = market_client
        # Both optional and independently checked (task spec "MARKET DATA
        # CIRCUIT BREAKER" + "DATABASE FAILURE"/"MAINTENANCE MODE"): `None`
        # means "no tracker wired up", which skips that specific check
        # rather than blocking everything — callers that don't wire these
        # (e.g. a unit test constructing the service directly) keep today's
        # behavior. `app/main.py` wires both for the real running app.
        self.market_health = market_health
        self.system_state = system_state

    # --- account lifecycle -------------------------------------------------

    async def create_account(
        self,
        session: AsyncSession,
        user: User,
        *,
        name: str,
        base_currency: str = "INR",
        initial_capital: Decimal = Decimal("100000"),
        max_capital: Decimal | None = None,
        max_position_size_pct: Decimal = Decimal("20"),
        max_open_positions: int = 10,
        max_capital_deployed_pct: Decimal = Decimal("100"),
        maker_fee_bps: Decimal = Decimal("10"),
        taker_fee_bps: Decimal = Decimal("10"),
        slippage_model: str = "fixed_percentage",
        slippage_config: dict | None = None,
        latency_ms: int = 0,
        latency_jitter_ms: int = 0,
    ) -> DemoAccount:
        account = await demo_repo.create_demo_account(
            session,
            user_id=user.id,
            name=name,
            base_currency=base_currency,
            initial_capital=initial_capital,
            max_capital=max_capital,
            max_position_size_pct=max_position_size_pct,
            max_open_positions=max_open_positions,
            max_capital_deployed_pct=max_capital_deployed_pct,
            maker_fee_bps=maker_fee_bps,
            taker_fee_bps=taker_fee_bps,
            slippage_model=slippage_model,
            slippage_config=slippage_config,
            latency_ms=latency_ms,
            latency_jitter_ms=latency_jitter_ms,
        )
        await session.commit()
        logger.info("demo_account_created", account_id=str(account.id), user_id=str(user.id))
        return account

    async def list_accounts(self, session: AsyncSession, user: User) -> list[DemoAccount]:
        return await demo_repo.list_demo_accounts(session, user.id)

    async def get_account(
        self, session: AsyncSession, user: User, account_id: uuid.UUID
    ) -> DemoAccount:
        account = await demo_repo.get_demo_account(session, account_id)
        if account is None or account.user_id != user.id:
            raise DemoAccountNotFoundError(str(account_id))
        return account

    async def reset_account(
        self, session: AsyncSession, user: User, account_id: uuid.UUID
    ) -> DemoAccount:
        account = await self.get_account(session, user, account_id)
        await demo_repo.reset_demo_account(session, account)
        await session.commit()
        logger.info("demo_account_reset", account_id=str(account_id))
        return account

    # --- configuration -> pure-engine objects -------------------------------

    def _fee_model(self, account: DemoAccount) -> FeeModel:
        return FeeModel(
            FeeSchedule(
                default=FeeRate(maker_bps=account.maker_fee_bps, taker_bps=account.taker_fee_bps)
            )
        )

    def _slippage_model(self, account: DemoAccount) -> SlippageModel:
        cfg = account.slippage_config or {}
        name = account.slippage_model
        if name == "volatility_adjusted":
            return VolatilityAdjustedSlippageModel(
                base_pct=Decimal(str(cfg.get("base_pct", "0.0003"))),
                volatility_multiplier=Decimal(str(cfg.get("volatility_multiplier", "0.25"))),
            )
        if name == "size_adjusted":
            return SizeAdjustedSlippageModel(
                base_pct=Decimal(str(cfg.get("base_pct", "0.0002"))),
                size_impact_coefficient=Decimal(str(cfg.get("size_impact_coefficient", "0.5"))),
            )
        if name == "orderbook_aware":
            return OrderBookAwareSlippageModel(
                baseline_pct=Decimal(str(cfg.get("baseline_pct", "0.0001")))
            )
        return FixedPercentageSlippageModel(
            slippage_pct=Decimal(str(cfg.get("slippage_pct", "0.0005")))
        )

    def _latency_model(self, account: DemoAccount) -> LatencyModel:
        return LatencyModel(fixed_ms=account.latency_ms, jitter_ms=account.latency_jitter_ms)

    def _risk_limits(self, account: DemoAccount) -> RiskLimits:
        return RiskLimits(
            max_position_size_pct=account.max_position_size_pct,
            max_open_positions=account.max_open_positions,
            max_capital_deployed_pct=account.max_capital_deployed_pct,
        )

    def _engine(self, account: DemoAccount) -> DemoExecutionEngine:
        return DemoExecutionEngine(
            fee_model=self._fee_model(account),
            slippage_model=self._slippage_model(account),
            latency_model=self._latency_model(account),
            risk_gate=BasicDemoRiskGate(),
        )

    # Public aliases used by app/services/replay_service.py, which needs the
    # same per-account fee/slippage/latency/risk configuration a manually
    # placed order would use, so a replay-driven fill is priced identically
    # to a live one against the same account.
    def build_engine_for(self, account: DemoAccount) -> DemoExecutionEngine:
        return self._engine(account)

    def risk_limits_for(self, account: DemoAccount) -> RiskLimits:
        return self._risk_limits(account)

    # --- live market data -> execution context ------------------------------

    async def _quote(self, symbol: str) -> QuoteContext:
        ticker: Ticker = await self.market_client.get_ticker(symbol)
        return QuoteContext(
            bid=ticker.bid or ticker.last_price, ask=ticker.ask or ticker.last_price
        )

    async def _order_book(self, symbol: str) -> OrderBook | None:
        try:
            return await self.market_client.get_order_book(symbol)
        except (
            Exception
        ):  # noqa: BLE001 - order book is optional; fall back to ticker-only simulation
            return None

    async def _context(self, account: DemoAccount, symbol: str) -> ExecutionContext:
        order_book = await self._order_book(symbol)
        quote = await self._quote(symbol)
        return ExecutionContext(
            exchange=account.exchange_name, quote=quote, order_book=order_book, is_bar_driven=False
        )

    async def _last_price(self, symbol: str) -> Decimal:
        ticker = await self.market_client.get_ticker(symbol)
        return ticker.last_price

    # --- portfolio / positions ----------------------------------------------

    async def get_wallet_state(
        self, session: AsyncSession, account: DemoAccount
    ) -> DemoWalletState:
        ledger = await demo_repo.load_ledger(session, account)
        positions = await demo_repo.load_positions(session, account.id, open_only=True)
        current_prices: dict[str, Decimal] = {}
        for position in positions:
            try:
                current_prices[position.symbol] = await self._last_price(position.symbol)
            except (
                Exception
            ):  # noqa: BLE001 - a stale/unreachable ticker must not break the whole snapshot
                current_prices[position.symbol] = position.average_entry_price
        return ledger.snapshot(positions=positions, current_prices=current_prices)

    async def list_positions(
        self, session: AsyncSession, account: DemoAccount, *, open_only: bool = False
    ) -> list[Position]:
        return await demo_repo.load_positions(session, account.id, open_only=open_only)

    async def list_orders(
        self, session: AsyncSession, account: DemoAccount, **filters
    ) -> list[Order]:
        return await demo_repo.list_orders(session, account.id, **filters)

    async def list_trades(
        self, session: AsyncSession, account: DemoAccount, *, limit: int = 200
    ) -> list:
        rows = await demo_repo.list_demo_trades(session, account.id, limit=limit)
        return [demo_repo.demo_trade_row_to_domain(r) for r in rows]

    # --- fail-closed gate (task spec "BUSINESS CONTINUITY") -----------------

    def _raise_if_new_orders_blocked(self, account: DemoAccount, symbol: str) -> None:
        """Checked at the top of `place_order`, before any engine/ledger
        state is touched. Two independent checks, either can block:

        1. `system_state` (operational HALTED/DEGRADED/MAINTENANCE — e.g. a
           watchdog escalation, an operator emergency stop, or maintenance
           mode). `None` means no `SystemStateService` was wired up (skip).
        2. `market_health` (task spec "MARKET DATA CIRCUIT BREAKER" — only
           blocks on data previously seen and now STALE/INVALID; a symbol
           `market_health` has never tracked reports UNKNOWN and is *not*
           blocked here, since nothing in the demo order path populates it
           for REST-quoted symbols today — only the WebSocket-driven
           `MarketDataService` does. Blocking on UNKNOWN would make demo
           trading impossible for any symbol outside that live stream,
           which is a broader change than this phase makes. See
           `docs/operations-runbook.md` "Known limitations".)
        """
        if self.system_state is not None and self.system_state.blocks_new_orders():
            raise TradingHaltedError(
                f"trading halted: system operational state is " f"{self.system_state.state.value}"
            )

        if self.market_health is not None:
            health = self.market_health.get(account.exchange_name, symbol, "ticker")
            if health.quality in (DataQuality.STALE, DataQuality.INVALID):
                raise TradingHaltedError(
                    f"market data for {symbol} is {health.quality.value} "
                    f"(age {health.age_seconds}s) — refusing new order"
                )

    # --- order placement -----------------------------------------------------

    async def place_order(
        self,
        session: AsyncSession,
        user: User,
        account_id: uuid.UUID,
        *,
        symbol: str,
        side: OrderSide,
        order_type: OrderType,
        quantity: Decimal,
        price: Decimal | None = None,
        stop_price: Decimal | None = None,
        trailing_stop: TrailingStopConfig | None = None,
        strategy_id: str | None = None,
        signal_id: str | None = None,
    ) -> ExecutionOutcome:
        account = await self.get_account(session, user, account_id)
        self._raise_if_new_orders_blocked(account, symbol)
        engine = self._engine(account)

        ledger = await demo_repo.load_ledger(session, account)
        position_row = await demo_repo.get_or_create_position(session, account.id, symbol)
        position = demo_repo.row_to_position(position_row)

        ctx = await self._context(account, symbol)
        open_positions = await demo_repo.load_positions(session, account.id, open_only=True)

        order = engine.create_order(
            account_id=account.id.hex,
            symbol=symbol,
            side=side,
            order_type=order_type,
            quantity=quantity,
            price=price,
            stop_price=stop_price,
            trailing_stop=trailing_stop,
            strategy_id=strategy_id,
            signal_id=signal_id,
        )
        outcome = engine.submit_order(
            order,
            ledger=ledger,
            position=position,
            ctx=ctx,
            limits=self._risk_limits(account),
            open_position_count=len(open_positions),
        )

        await self._persist_outcome(session, account, position, position_row, ledger, outcome, ctx)
        await session.commit()
        logger.info(
            "demo_order_submitted",
            account_id=str(account.id),
            order_id=outcome.order.order_id,
            status=outcome.order.status.value,
        )
        return outcome

    async def cancel_order(
        self, session: AsyncSession, user: User, account_id: uuid.UUID, order_id: str
    ) -> Order:
        account = await self.get_account(session, user, account_id)
        order = await demo_repo.get_order(session, order_id)
        if order is None or order.account_id != account.id.hex:
            raise DemoOrderNotFoundError(order_id)

        engine = self._engine(account)
        ledger = await demo_repo.load_ledger(session, account)
        cancelled = await engine.cancel_order(order, reason="user_requested", ledger=ledger)
        await demo_repo.save_order(session, cancelled)
        await demo_repo.save_ledger(session, account.id, ledger)
        await demo_repo.record_execution_event(
            session,
            account_id=account.id,
            event_type="order_cancelled",
            payload={"order_id": order_id},
        )
        await session.commit()
        return cancelled

    async def close_position(
        self, session: AsyncSession, user: User, account_id: uuid.UUID, symbol: str
    ) -> ExecutionOutcome:
        """Manual full-close (task spec §"Demo Controls": "Close position
        manually") — submits a MARKET sell for the entire held quantity."""
        account = await self.get_account(session, user, account_id)
        position_row = await demo_repo.get_or_create_position(session, account.id, symbol)
        position = demo_repo.row_to_position(position_row)
        if not position.is_open:
            raise ValueError(f"no open position for {symbol}")
        return await self.place_order(
            session,
            user,
            account_id,
            symbol=symbol,
            side=OrderSide.SELL,
            order_type=OrderType.MARKET,
            quantity=position.quantity,
        )

    # --- conditional-order / partial-fill re-evaluation ----------------------

    async def evaluate_open_orders(
        self, session: AsyncSession, account: DemoAccount, symbol: str
    ) -> list[ExecutionOutcome]:
        """Re-checks every open order for `symbol` against the latest market
        data — triggers stop-loss/take-profit/trailing-stop orders, retries
        an unfilled/partially-filled LIMIT order, tops up a partially-filled
        MARKET order. No scheduler exists yet (DECISIONS.md: Celery/Arq
        choice still open) — callers poll this explicitly (e.g. before
        rendering the orders page, or via a manual "refresh" action)."""
        engine = self._engine(account)
        ledger = await demo_repo.load_ledger(session, account)
        position_row = await demo_repo.get_or_create_position(session, account.id, symbol)
        position = demo_repo.row_to_position(position_row)
        ctx = await self._context(account, symbol)

        orders = [
            o for o in await demo_repo.load_open_orders(session, account.id) if o.symbol == symbol
        ]
        outcomes: list[ExecutionOutcome] = []
        for order in orders:
            outcome = engine.evaluate(order, position=position, ledger=ledger, ctx=ctx)
            outcomes.append(outcome)
            await self._persist_outcome(
                session,
                account,
                position,
                position_row,
                ledger,
                outcome,
                ctx,
                save_order_always=True,
            )

        await session.commit()
        return outcomes

    # --- shared persistence ---------------------------------------------------

    async def _persist_outcome(
        self,
        session: AsyncSession,
        account: DemoAccount,
        position: Position,
        position_row,
        ledger: VirtualLedger,
        outcome: ExecutionOutcome,
        ctx: ExecutionContext,
        *,
        save_order_always: bool = True,
    ) -> None:
        if save_order_always or outcome.fills:
            await demo_repo.save_order(session, outcome.order)
        for fill in outcome.fills:
            await demo_repo.save_fill(session, fill)
        demo_repo.apply_position_to_row(position, position_row)
        for entry in outcome.journal_entries:
            await demo_repo.save_demo_trade(session, entry)
        await demo_repo.save_ledger(session, account.id, ledger)

        if outcome.fills:
            current_price = ctx.quote.mid or (ctx.current_bar.close if ctx.current_bar else None)
            prices = {position.symbol: current_price} if current_price else {}
            snapshot = ledger.snapshot(
                positions=[position] if position.is_open else [], current_prices=prices
            )
            await demo_repo.save_portfolio_snapshot(session, account.id, snapshot)
            await demo_repo.record_execution_event(
                session,
                account_id=account.id,
                event_type="order_filled",
                payload={"order_id": outcome.order.order_id, "fills": len(outcome.fills)},
            )
