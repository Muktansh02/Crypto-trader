"""Canonical, exchange-neutral trading domain models for Demo Trading,
Market Replay, and Backtesting (ROADMAP.md repo-Phase 6/7 — see DECISIONS.md
for the external-task-vs-repo phase numbering mapping).

These models back the *simulated* trading path only. Nothing here is wired
to `app/exchanges/base.py::ExecutionInterface` or any exchange adapter's
order-placement capability — there is none. `Order`/`Fill`/`Position` exist
purely as in-process/DB-backed simulation state (`app/execution/`,
`app/portfolio/`), never as input to a real exchange call.

Money/quantity fields are `Decimal`, never `float` (DATABASE.md §2). IDs are
plain `str` (uuid4 hex), matching the domain layer's DB-agnostic convention
used throughout `app/domain/` — repositories translate to/from `uuid.UUID`
at the persistence boundary.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def new_id() -> str:
    return uuid.uuid4().hex


class CanonicalModel(BaseModel):
    """Immutable value objects: events, fills, signals, decisions, journal
    entries — anything that is recorded once and never mutated in place."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class MutableModel(BaseModel):
    """Aggregate state objects whose fields change over their lifetime
    (`Order`, `Position`, `DemoWallet`) — mutated via explicit methods only,
    never by callers reaching into fields directly from outside `execution/`
    or `portfolio/`."""

    model_config = ConfigDict(validate_assignment=True, extra="forbid")


# --- Orders ---------------------------------------------------------------


class OrderSide(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    MARKET = "market"
    LIMIT = "limit"
    STOP_LOSS = "stop_loss"
    TAKE_PROFIT = "take_profit"
    STOP_LIMIT = "stop_limit"
    TRAILING_STOP = "trailing_stop"


class OrderStatus(str, Enum):
    CREATED = "created"
    SUBMITTED = "submitted"
    OPEN = "open"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    REJECTED = "rejected"
    FAILED = "failed"


TERMINAL_ORDER_STATUSES = frozenset(
    {
        OrderStatus.FILLED,
        OrderStatus.CANCELLED,
        OrderStatus.EXPIRED,
        OrderStatus.REJECTED,
        OrderStatus.FAILED,
    }
)

# Order types that are "conditional" — created OPEN but not eligible for
# immediate execution simulation; they wait for a trigger condition
# (app/execution/stops.py) before becoming an effective MARKET/LIMIT fill.
CONDITIONAL_ORDER_TYPES = frozenset(
    {OrderType.STOP_LOSS, OrderType.TAKE_PROFIT, OrderType.STOP_LIMIT, OrderType.TRAILING_STOP}
)


class TrailingStopConfig(CanonicalModel):
    """Trailing-stop parameters. Exactly one of `trail_percent`/`trail_amount`
    is set. `current_stop_price` is the live, monotonically-favorable stop
    level — the stop never moves backward (task spec §"Trailing Stop")."""

    trail_percent: Decimal | None = None
    trail_amount: Decimal | None = None
    high_water_mark: Decimal
    current_stop_price: Decimal

    @model_validator(mode="after")
    def _exactly_one_trail_mode(self) -> TrailingStopConfig:
        if (self.trail_percent is None) == (self.trail_amount is None):
            raise ValueError("exactly one of trail_percent or trail_amount must be set")
        return self


class Order(MutableModel):
    order_id: str = Field(default_factory=new_id)
    client_order_id: str = Field(default_factory=new_id)
    account_id: str
    symbol: str
    side: OrderSide
    order_type: OrderType
    status: OrderStatus = OrderStatus.CREATED

    requested_quantity: Decimal
    price: Decimal | None = None  # limit price for LIMIT/STOP_LIMIT
    stop_price: Decimal | None = None  # trigger price for STOP_LOSS/TAKE_PROFIT/STOP_LIMIT
    trailing_stop: TrailingStopConfig | None = None

    filled_quantity: Decimal = Decimal(0)
    average_fill_price: Decimal | None = None
    fees: Decimal = Decimal(0)
    slippage_cost: Decimal = Decimal(0)

    created_at: dt.datetime = Field(default_factory=utcnow)
    submitted_at: dt.datetime | None = None
    filled_at: dt.datetime | None = None
    cancelled_at: dt.datetime | None = None

    execution_reason: str | None = None
    strategy_id: str | None = None
    signal_id: str | None = None
    risk_decision_id: str | None = None

    @property
    def remaining_quantity(self) -> Decimal:
        return self.requested_quantity - self.filled_quantity

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_ORDER_STATUSES

    @field_validator("requested_quantity")
    @classmethod
    def _qty_positive(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("requested_quantity must be positive")
        return v

    @model_validator(mode="after")
    def _type_specific_fields(self) -> Order:
        if self.order_type in (OrderType.LIMIT, OrderType.STOP_LIMIT) and self.price is None:
            raise ValueError(f"{self.order_type.value} orders require `price`")
        if (
            self.order_type in (OrderType.STOP_LOSS, OrderType.TAKE_PROFIT, OrderType.STOP_LIMIT)
            and self.stop_price is None
        ):
            raise ValueError(f"{self.order_type.value} orders require `stop_price`")
        if self.order_type == OrderType.TRAILING_STOP and self.trailing_stop is None:
            raise ValueError("trailing_stop orders require `trailing_stop` config")
        return self


class Fill(CanonicalModel):
    """One execution event against an order. Multiple fills per order support
    partial fills (task spec §"Partial Fills")."""

    fill_id: str = Field(default_factory=new_id)
    order_id: str
    account_id: str
    symbol: str
    side: OrderSide
    quantity: Decimal
    price: Decimal
    fee: Decimal
    slippage: Decimal = Decimal(0)
    bid: Decimal | None = None
    ask: Decimal | None = None
    mid: Decimal | None = None
    spread: Decimal | None = None
    spread_pct: Decimal | None = None
    liquidity_source: str = (
        "orderbook"  # "orderbook" | "synthetic_candle_volume" | "fallback_ticker"
    )
    latency_ms: int = 0
    executed_at: dt.datetime = Field(default_factory=utcnow)

    @field_validator("quantity", "price")
    @classmethod
    def _positive(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("fill quantity/price must be positive")
        return v


# --- Positions & Portfolio --------------------------------------------------


class Position(MutableModel):
    position_id: str = Field(default_factory=new_id)
    account_id: str
    symbol: str
    quantity: Decimal = Decimal(0)  # signed: positive = long, spot-only so never negative here
    average_entry_price: Decimal = Decimal(0)
    realized_pnl: Decimal = Decimal(0)
    fees_paid: Decimal = Decimal(0)
    opened_at: dt.datetime | None = None
    closed_at: dt.datetime | None = None
    updated_at: dt.datetime = Field(default_factory=utcnow)

    @property
    def is_open(self) -> bool:
        return self.quantity > 0

    def market_value(self, current_price: Decimal) -> Decimal:
        return self.quantity * current_price

    def unrealized_pnl(self, current_price: Decimal) -> Decimal:
        if self.quantity <= 0:
            return Decimal(0)
        return (current_price - self.average_entry_price) * self.quantity

    def exposure_pct(self, current_price: Decimal, portfolio_value: Decimal) -> Decimal:
        if portfolio_value <= 0:
            return Decimal(0)
        return (self.market_value(current_price) / portfolio_value) * Decimal(100)


class DemoWalletState(CanonicalModel):
    """Point-in-time snapshot of wallet accounting — returned by the ledger,
    never mutated directly (the ledger is the sole writer of truth)."""

    account_id: str
    base_currency: str
    available_balance: Decimal
    locked_balance: Decimal
    cash_value: Decimal
    asset_value: Decimal
    portfolio_value: Decimal
    unrealized_pnl: Decimal
    realized_pnl: Decimal
    fees_paid_total: Decimal
    total_return: Decimal
    return_pct: Decimal
    as_of: dt.datetime = Field(default_factory=utcnow)


class TradeJournalEntry(CanonicalModel):
    """A closed round-trip trade record — one entry per position close (or
    partial close). Immutable once written (task spec §"Trade Journal")."""

    trade_id: str = Field(default_factory=new_id)
    account_id: str | None = None
    backtest_id: str | None = None
    symbol: str
    side: OrderSide
    order_type: OrderType
    entry_price: Decimal
    exit_price: Decimal
    quantity: Decimal
    gross_pnl: Decimal
    fees: Decimal
    slippage: Decimal
    net_pnl: Decimal
    strategy_id: str | None = None
    signal_id: str | None = None
    opened_at: dt.datetime
    closed_at: dt.datetime
    reason: str = "position_closed"
    market_conditions: dict = Field(default_factory=dict)
    risk_config: dict = Field(default_factory=dict)
    execution_details: dict = Field(default_factory=dict)

    @property
    def holding_duration_seconds(self) -> float:
        return (self.closed_at - self.opened_at).total_seconds()

    @model_validator(mode="after")
    def _scoped_to_exactly_one_context(self) -> TradeJournalEntry:
        if (self.account_id is None) == (self.backtest_id is None):
            raise ValueError("exactly one of account_id or backtest_id must be set")
        return self
