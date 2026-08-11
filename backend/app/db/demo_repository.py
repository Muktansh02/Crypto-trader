"""Persistence for Phase 5 (Demo Trading / Backtesting / Replay) domain
models. Kept separate from `app/db/repository.py` (market-data persistence)
per CLAUDE.md: "prefer a new module over overloading an existing one with
unrelated responsibility."

Conversion convention: domain-layer entity IDs are uuid4 hex strings
(`app.domain.trading.new_id()`); DB primary keys are `uuid.UUID`. `_to_uuid`/
`_from_uuid` convert losslessly between the two at this boundary only —
nothing above this module (execution/portfolio/backtesting engines) ever
sees a raw `uuid.UUID`.

Recovery (task spec §"Recovery"): `load_ledger`/`load_open_orders`/
`load_positions` are the read side that reconstructs full in-memory demo
account state from the database after an application restart —
`locked_asset_quantities` in particular is *derived* (summed from currently
open/partially-filled SELL orders) rather than stored redundantly, so it can
never drift out of sync with the orders that actually created the lock.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Backtest,
    BacktestEquityPoint,
    BacktestTrade,
    DemoAccount,
    DemoFill,
    DemoOrder,
    DemoPortfolioSnapshot,
    DemoPosition,
    DemoTrade,
    DemoWallet,
    ExecutionEvent,
    MarketReplaySession,
)
from app.domain.trading import (
    DemoWalletState,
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
from app.portfolio.ledger import VirtualLedger

OPEN_ORDER_STATUSES = (OrderStatus.OPEN.value, OrderStatus.PARTIALLY_FILLED.value)


def _to_uuid(id_: str) -> uuid.UUID:
    return uuid.UUID(hex=id_)


def _from_uuid(id_: uuid.UUID) -> str:
    return id_.hex


# --- DemoAccount / DemoWallet -----------------------------------------


async def create_demo_account(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    name: str,
    base_currency: str,
    initial_capital: Decimal,
    exchange_name: str = "coindcx",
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
    account = DemoAccount(
        id=uuid.uuid4(),
        user_id=user_id,
        name=name,
        exchange_name=exchange_name,
        base_currency=base_currency,
        initial_capital=initial_capital,
        max_capital=max_capital,
        max_position_size_pct=max_position_size_pct,
        max_open_positions=max_open_positions,
        max_capital_deployed_pct=max_capital_deployed_pct,
        maker_fee_bps=maker_fee_bps,
        taker_fee_bps=taker_fee_bps,
        slippage_model=slippage_model,
        slippage_config=slippage_config or {},
        latency_ms=latency_ms,
        latency_jitter_ms=latency_jitter_ms,
    )
    session.add(account)
    await session.flush()
    session.add(
        DemoWallet(id=uuid.uuid4(), account_id=account.id, available_balance=initial_capital)
    )
    return account


async def get_demo_account(session: AsyncSession, account_id: uuid.UUID) -> DemoAccount | None:
    result = await session.execute(select(DemoAccount).where(DemoAccount.id == account_id))
    return result.scalar_one_or_none()


async def list_demo_accounts(session: AsyncSession, user_id: uuid.UUID) -> list[DemoAccount]:
    result = await session.execute(
        select(DemoAccount).where(DemoAccount.user_id == user_id).order_by(DemoAccount.created_at)
    )
    return list(result.scalars().all())


async def get_demo_wallet(session: AsyncSession, account_id: uuid.UUID) -> DemoWallet | None:
    result = await session.execute(select(DemoWallet).where(DemoWallet.account_id == account_id))
    return result.scalar_one_or_none()


async def _require_wallet(session: AsyncSession, account_id: uuid.UUID) -> DemoWallet:
    """`create_demo_account` always creates the 1:1 `DemoWallet` row in the
    same transaction, so a missing wallet for an existing account indicates
    a data-integrity bug, not a normal "not found" case — raise loudly
    rather than returning `None` and forcing every caller to re-check."""
    wallet = await get_demo_wallet(session, account_id)
    if wallet is None:
        raise LookupError(
            f"demo_wallets row missing for account_id={account_id} (data integrity bug)"
        )
    return wallet


async def reset_demo_account(session: AsyncSession, account: DemoAccount) -> None:
    """Task spec §"Demo Controls": "Reset demo account" — wipes orders,
    fills, positions, and trade journal, and restores the wallet to
    `initial_capital`. Does not delete the account row itself (keeps its
    id/config)."""
    for model in (DemoOrder, DemoFill, DemoPosition, DemoTrade, DemoPortfolioSnapshot):
        result = await session.execute(select(model.id).where(model.account_id == account.id))
        ids = [row[0] for row in result.all()]
        if ids:
            await session.execute(delete(model).where(model.id.in_(ids)))

    wallet = await _require_wallet(session, account.id)
    wallet.available_balance = account.initial_capital
    wallet.locked_balance = Decimal(0)
    wallet.realized_pnl_total = Decimal(0)
    wallet.fees_paid_total = Decimal(0)
    account.status = "active"
    account.reset_at = utcnow()


async def _locked_asset_quantities(
    session: AsyncSession, account_id: uuid.UUID
) -> dict[str, Decimal]:
    result = await session.execute(
        select(DemoOrder.symbol, func.sum(DemoOrder.requested_quantity - DemoOrder.filled_quantity))
        .where(
            DemoOrder.account_id == account_id,
            DemoOrder.side == OrderSide.SELL.value,
            DemoOrder.status.in_(OPEN_ORDER_STATUSES),
        )
        .group_by(DemoOrder.symbol)
    )
    return {symbol: (qty or Decimal(0)) for symbol, qty in result.all()}


async def load_ledger(session: AsyncSession, account: DemoAccount) -> VirtualLedger:
    wallet = await _require_wallet(session, account.id)
    ledger = VirtualLedger(
        account_id=_from_uuid(account.id),
        base_currency=account.base_currency,
        initial_capital=account.initial_capital,
        available_balance=wallet.available_balance,
        locked_balance=wallet.locked_balance,
        realized_pnl_total=wallet.realized_pnl_total,
        fees_paid_total=wallet.fees_paid_total,
    )
    ledger.locked_asset_quantities = await _locked_asset_quantities(session, account.id)
    return ledger


async def save_ledger(session: AsyncSession, account_id: uuid.UUID, ledger: VirtualLedger) -> None:
    wallet = await _require_wallet(session, account_id)
    wallet.available_balance = ledger.available_balance
    wallet.locked_balance = ledger.locked_balance
    wallet.realized_pnl_total = ledger.realized_pnl_total
    wallet.fees_paid_total = ledger.fees_paid_total


# --- Orders --------------------------------------------------------------


def _order_to_row(order: Order, row: DemoOrder | None = None) -> DemoOrder:
    row = row or DemoOrder(id=_to_uuid(order.order_id))
    row.client_order_id = _to_uuid(order.client_order_id)
    row.account_id = _to_uuid(order.account_id)
    row.symbol = order.symbol
    row.side = order.side.value
    row.order_type = order.order_type.value
    row.status = order.status.value
    row.requested_quantity = order.requested_quantity
    row.price = order.price
    row.stop_price = order.stop_price
    row.trailing_stop = order.trailing_stop.model_dump(mode="json") if order.trailing_stop else None
    row.filled_quantity = order.filled_quantity
    row.average_fill_price = order.average_fill_price
    row.fees = order.fees
    row.slippage_cost = order.slippage_cost
    row.created_at = order.created_at
    row.submitted_at = order.submitted_at
    row.filled_at = order.filled_at
    row.cancelled_at = order.cancelled_at
    row.execution_reason = order.execution_reason
    row.strategy_id = order.strategy_id
    row.signal_id = order.signal_id
    row.risk_decision_id = order.risk_decision_id
    return row


def row_to_order(row: DemoOrder) -> Order:
    return Order(
        order_id=_from_uuid(row.id),
        client_order_id=_from_uuid(row.client_order_id),
        account_id=_from_uuid(row.account_id),
        symbol=row.symbol,
        side=OrderSide(row.side),
        order_type=OrderType(row.order_type),
        status=OrderStatus(row.status),
        requested_quantity=row.requested_quantity,
        price=row.price,
        stop_price=row.stop_price,
        trailing_stop=TrailingStopConfig(**row.trailing_stop) if row.trailing_stop else None,
        filled_quantity=row.filled_quantity,
        average_fill_price=row.average_fill_price,
        fees=row.fees,
        slippage_cost=row.slippage_cost,
        created_at=row.created_at,
        submitted_at=row.submitted_at,
        filled_at=row.filled_at,
        cancelled_at=row.cancelled_at,
        execution_reason=row.execution_reason,
        strategy_id=row.strategy_id,
        signal_id=row.signal_id,
        risk_decision_id=row.risk_decision_id,
    )


async def save_order(session: AsyncSession, order: Order) -> DemoOrder:
    existing = await session.get(DemoOrder, _to_uuid(order.order_id))
    row = _order_to_row(order, existing)
    if existing is None:
        session.add(row)
    return row


async def get_order(session: AsyncSession, order_id: str) -> Order | None:
    row = await session.get(DemoOrder, _to_uuid(order_id))
    return row_to_order(row) if row else None


async def list_orders(
    session: AsyncSession,
    account_id: uuid.UUID,
    *,
    symbol: str | None = None,
    status: OrderStatus | None = None,
    limit: int = 100,
) -> list[Order]:
    stmt = select(DemoOrder).where(DemoOrder.account_id == account_id)
    if symbol:
        stmt = stmt.where(DemoOrder.symbol == symbol)
    if status:
        stmt = stmt.where(DemoOrder.status == status.value)
    stmt = stmt.order_by(DemoOrder.created_at.desc()).limit(limit)
    result = await session.execute(stmt)
    return [row_to_order(r) for r in result.scalars().all()]


async def load_open_orders(session: AsyncSession, account_id: uuid.UUID) -> list[Order]:
    result = await session.execute(
        select(DemoOrder).where(
            DemoOrder.account_id == account_id, DemoOrder.status.in_(OPEN_ORDER_STATUSES)
        )
    )
    return [row_to_order(r) for r in result.scalars().all()]


# --- Fills -----------------------------------------------------------------


async def save_fill(session: AsyncSession, fill: Fill) -> DemoFill:
    row = DemoFill(
        id=_to_uuid(fill.fill_id),
        order_id=_to_uuid(fill.order_id),
        account_id=_to_uuid(fill.account_id),
        symbol=fill.symbol,
        side=fill.side.value,
        quantity=fill.quantity,
        price=fill.price,
        fee=fill.fee,
        slippage=fill.slippage,
        bid=fill.bid,
        ask=fill.ask,
        mid=fill.mid,
        spread=fill.spread,
        spread_pct=fill.spread_pct,
        liquidity_source=fill.liquidity_source,
        latency_ms=fill.latency_ms,
        executed_at=fill.executed_at,
    )
    session.add(row)
    return row


async def list_fills_for_order(session: AsyncSession, order_id: str) -> list[DemoFill]:
    result = await session.execute(
        select(DemoFill)
        .where(DemoFill.order_id == _to_uuid(order_id))
        .order_by(DemoFill.executed_at)
    )
    return list(result.scalars().all())


# --- Positions ---------------------------------------------------------


async def get_or_create_position(
    session: AsyncSession, account_id: uuid.UUID, symbol: str
) -> DemoPosition:
    result = await session.execute(
        select(DemoPosition).where(
            DemoPosition.account_id == account_id, DemoPosition.symbol == symbol
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        row = DemoPosition(id=uuid.uuid4(), account_id=account_id, symbol=symbol)
        session.add(row)
        await session.flush()
    return row


def row_to_position(row: DemoPosition) -> Position:
    return Position(
        position_id=_from_uuid(row.id),
        account_id=_from_uuid(row.account_id),
        symbol=row.symbol,
        quantity=row.quantity,
        average_entry_price=row.average_entry_price,
        realized_pnl=row.realized_pnl,
        fees_paid=row.fees_paid,
        opened_at=row.opened_at,
        closed_at=row.closed_at,
        updated_at=row.updated_at,
    )


def apply_position_to_row(position: Position, row: DemoPosition) -> None:
    row.quantity = position.quantity
    row.average_entry_price = position.average_entry_price
    row.realized_pnl = position.realized_pnl
    row.fees_paid = position.fees_paid
    row.opened_at = position.opened_at
    row.closed_at = position.closed_at
    row.updated_at = position.updated_at


async def load_positions(
    session: AsyncSession, account_id: uuid.UUID, *, open_only: bool = False
) -> list[Position]:
    stmt = select(DemoPosition).where(DemoPosition.account_id == account_id)
    if open_only:
        stmt = stmt.where(DemoPosition.quantity > 0)
    result = await session.execute(stmt)
    return [row_to_position(r) for r in result.scalars().all()]


# --- Trade journal (demo) ------------------------------------------------


async def save_demo_trade(session: AsyncSession, entry: TradeJournalEntry) -> DemoTrade:
    if entry.account_id is None:
        raise ValueError("save_demo_trade requires a TradeJournalEntry scoped to account_id")
    row = DemoTrade(
        id=_to_uuid(entry.trade_id),
        account_id=_to_uuid(entry.account_id),
        symbol=entry.symbol,
        side=entry.side.value,
        order_type=entry.order_type.value,
        entry_price=entry.entry_price,
        exit_price=entry.exit_price,
        quantity=entry.quantity,
        gross_pnl=entry.gross_pnl,
        fees=entry.fees,
        slippage=entry.slippage,
        net_pnl=entry.net_pnl,
        strategy_id=entry.strategy_id,
        signal_id=entry.signal_id,
        opened_at=entry.opened_at,
        closed_at=entry.closed_at,
        reason=entry.reason,
        market_conditions=entry.market_conditions,
        risk_config=entry.risk_config,
        execution_details=entry.execution_details,
    )
    session.add(row)
    return row


async def list_demo_trades(
    session: AsyncSession, account_id: uuid.UUID, *, limit: int = 200
) -> list[DemoTrade]:
    result = await session.execute(
        select(DemoTrade)
        .where(DemoTrade.account_id == account_id)
        .order_by(DemoTrade.closed_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


def demo_trade_row_to_domain(row: DemoTrade) -> TradeJournalEntry:
    return TradeJournalEntry(
        trade_id=_from_uuid(row.id),
        account_id=_from_uuid(row.account_id),
        symbol=row.symbol,
        side=OrderSide(row.side),
        order_type=OrderType(row.order_type),
        entry_price=row.entry_price,
        exit_price=row.exit_price,
        quantity=row.quantity,
        gross_pnl=row.gross_pnl,
        fees=row.fees,
        slippage=row.slippage,
        net_pnl=row.net_pnl,
        strategy_id=row.strategy_id,
        signal_id=row.signal_id,
        opened_at=row.opened_at,
        closed_at=row.closed_at,
        reason=row.reason,
        market_conditions=row.market_conditions,
        risk_config=row.risk_config,
        execution_details=row.execution_details,
    )


# --- Portfolio snapshots -------------------------------------------------


async def save_portfolio_snapshot(
    session: AsyncSession, account_id: uuid.UUID, state: DemoWalletState
) -> None:
    session.add(
        DemoPortfolioSnapshot(
            id=uuid.uuid4(),
            account_id=account_id,
            time=state.as_of,
            cash_value=state.cash_value,
            asset_value=state.asset_value,
            portfolio_value=state.portfolio_value,
            unrealized_pnl=state.unrealized_pnl,
            realized_pnl=state.realized_pnl,
            fees_paid_total=state.fees_paid_total,
            total_return=state.total_return,
            return_pct=state.return_pct,
        )
    )


async def list_portfolio_snapshots(
    session: AsyncSession, account_id: uuid.UUID, *, limit: int = 500
) -> list[DemoPortfolioSnapshot]:
    result = await session.execute(
        select(DemoPortfolioSnapshot)
        .where(DemoPortfolioSnapshot.account_id == account_id)
        .order_by(DemoPortfolioSnapshot.time)
        .limit(limit)
    )
    return list(result.scalars().all())


# --- Backtests -----------------------------------------------------------


async def create_backtest(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    backtest_id: str,
    name: str | None,
    symbol: str,
    interval: str,
    exchange: str,
    base_currency: str,
    start_time: dt.datetime,
    end_time: dt.datetime,
    initial_capital: Decimal,
    config: dict,
) -> Backtest:
    row = Backtest(
        id=_to_uuid(backtest_id),
        user_id=user_id,
        name=name,
        symbol=symbol,
        interval=interval,
        exchange=exchange,
        base_currency=base_currency,
        start_time=start_time,
        end_time=end_time,
        initial_capital=initial_capital,
        status="running",
        config=config,
    )
    session.add(row)
    return row


async def get_backtest(session: AsyncSession, backtest_id: uuid.UUID) -> Backtest | None:
    return await session.get(Backtest, backtest_id)


async def list_backtests(
    session: AsyncSession, user_id: uuid.UUID, *, limit: int = 100
) -> list[Backtest]:
    result = await session.execute(
        select(Backtest)
        .where(Backtest.user_id == user_id)
        .order_by(Backtest.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())


async def finalize_backtest(session: AsyncSession, row: Backtest, result) -> None:
    """`result` is a `app.backtesting.runner.BacktestResult`."""
    row.status = result.status
    row.final_capital = result.final_capital
    row.dataset_version = result.reproducibility.dataset_version
    row.strategy_version = result.reproducibility.strategy_version
    row.config_version = result.reproducibility.config_version
    row.fee_model_version = result.reproducibility.fee_model_version
    row.slippage_model_version = result.reproducibility.slippage_model_version
    row.execution_model_version = result.reproducibility.execution_model_version
    row.software_version = result.reproducibility.software_version
    row.warnings = result.warnings
    row.completed_at = utcnow()

    metrics = result.metrics
    if metrics is not None:
        row.total_return_pct = metrics.total_return_pct
        row.max_drawdown_pct = metrics.max_drawdown_pct
        row.sharpe_ratio = metrics.sharpe_ratio
        row.sortino_ratio = metrics.sortino_ratio
        row.calmar_ratio = metrics.calmar_ratio
        row.win_rate = metrics.win_rate
        row.profit_factor = metrics.profit_factor
        row.num_trades = metrics.num_trades

    for entry in result.trades:
        session.add(
            BacktestTrade(
                id=_to_uuid(entry.trade_id),
                backtest_id=row.id,
                symbol=entry.symbol,
                side=entry.side.value,
                order_type=entry.order_type.value,
                entry_price=entry.entry_price,
                exit_price=entry.exit_price,
                quantity=entry.quantity,
                gross_pnl=entry.gross_pnl,
                fees=entry.fees,
                slippage=entry.slippage,
                net_pnl=entry.net_pnl,
                strategy_id=entry.strategy_id,
                signal_id=entry.signal_id,
                opened_at=entry.opened_at,
                closed_at=entry.closed_at,
                reason=entry.reason,
                market_conditions=entry.market_conditions,
                risk_config=entry.risk_config,
                execution_details=entry.execution_details,
            )
        )

    for time, value in result.equity_curve:
        session.add(
            BacktestEquityPoint(
                id=uuid.uuid4(), backtest_id=row.id, time=time, portfolio_value=value
            )
        )


async def list_backtest_trades(
    session: AsyncSession, backtest_id: uuid.UUID
) -> list[BacktestTrade]:
    result = await session.execute(
        select(BacktestTrade)
        .where(BacktestTrade.backtest_id == backtest_id)
        .order_by(BacktestTrade.closed_at)
    )
    return list(result.scalars().all())


async def list_backtest_equity_curve(
    session: AsyncSession, backtest_id: uuid.UUID
) -> list[BacktestEquityPoint]:
    result = await session.execute(
        select(BacktestEquityPoint)
        .where(BacktestEquityPoint.backtest_id == backtest_id)
        .order_by(BacktestEquityPoint.time)
    )
    return list(result.scalars().all())


# --- Market replay sessions ------------------------------------------------


async def create_replay_session(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    demo_account_id: uuid.UUID | None,
    symbol: str,
    interval: str,
    exchange: str,
    start_time: dt.datetime,
    end_time: dt.datetime,
    initial_capital: Decimal,
) -> MarketReplaySession:
    row = MarketReplaySession(
        id=uuid.uuid4(),
        user_id=user_id,
        demo_account_id=demo_account_id,
        symbol=symbol,
        interval=interval,
        exchange=exchange,
        start_time=start_time,
        end_time=end_time,
        initial_capital=initial_capital,
    )
    session.add(row)
    return row


async def get_replay_session(
    session: AsyncSession, session_id: uuid.UUID
) -> MarketReplaySession | None:
    return await session.get(MarketReplaySession, session_id)


async def list_replay_sessions(
    session: AsyncSession, user_id: uuid.UUID
) -> list[MarketReplaySession]:
    result = await session.execute(
        select(MarketReplaySession)
        .where(MarketReplaySession.user_id == user_id)
        .order_by(MarketReplaySession.created_at.desc())
    )
    return list(result.scalars().all())


async def update_replay_progress(
    session: AsyncSession,
    row: MarketReplaySession,
    *,
    cursor_index: int,
    status: str,
    speed: str | None = None,
) -> None:
    row.cursor_index = cursor_index
    row.status = status
    if speed is not None:
        row.speed = speed


# --- Execution events (append-only audit log) -----------------------------


async def record_execution_event(
    session: AsyncSession,
    *,
    account_id: uuid.UUID | None = None,
    backtest_id: uuid.UUID | None = None,
    event_type: str,
    payload: dict | None = None,
) -> None:
    session.add(
        ExecutionEvent(
            id=uuid.uuid4(),
            account_id=account_id,
            backtest_id=backtest_id,
            event_type=event_type,
            payload=payload or {},
        )
    )


async def list_execution_events(
    session: AsyncSession,
    *,
    account_id: uuid.UUID,
    event_type: str | None = None,
    limit: int = 100,
) -> list[ExecutionEvent]:
    stmt = (
        select(ExecutionEvent)
        .where(ExecutionEvent.account_id == account_id)
        .order_by(ExecutionEvent.time.desc())
        .limit(limit)
    )
    if event_type is not None:
        stmt = stmt.where(ExecutionEvent.event_type == event_type)
    result = await session.execute(stmt)
    return list(result.scalars().all())
