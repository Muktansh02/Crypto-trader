"""SQLAlchemy models for Phase 4.

Naming/typing per DATABASE.md §2: snake_case plural tables, UUID `id`,
`<table_singular>_id` foreign keys, `created_at`/`updated_at` as UTC
`timestamptz`, monetary/quantity columns `NUMERIC` (never float).

Scope note (see DECISIONS.md ADR-010): `users`/`accounts` here are a
deliberately minimal subset of the full schema DATABASE.md §3 describes for
Phase 1 (no roles/MFA/RBAC tables) — just enough to own encrypted exchange
credentials and gate the API in this phase. Extending to the full Phase 1
schema is additive, not a breaking migration.

`market_trades` (not `trades`): DATABASE.md §3 already reserves `trades` for
order *fills* (Phase 6+). This table holds raw exchange trade prints instead,
matching the `ticks` hypertable concept in DATABASE.md §4.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Uuid as SAUuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

PRICE = Numeric(38, 18)
QUANTITY = Numeric(38, 18)


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(SAUuid(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class TimestampMixin:
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class User(Base, TimestampMixin):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _uuid_pk()
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)

    accounts: Mapped[list[Account]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class Account(Base, TimestampMixin):
    __tablename__ = "accounts"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    exchange_name: Mapped[str] = mapped_column(String(50), nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)

    user: Mapped[User] = relationship(back_populates="accounts")
    credentials: Mapped[ExchangeCredential | None] = relationship(
        back_populates="account", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (Index("ix_accounts_user_id_exchange", "user_id", "exchange_name"),)


class ExchangeCredential(Base, TimestampMixin):
    """Envelope-encrypted CoinDCX API credentials. Plaintext never touches this
    table — see app/services/credential_vault.py. `rotated_at` is set whenever
    the underlying secret (not just the wrapping key) is replaced."""

    __tablename__ = "exchange_credentials"

    id: Mapped[uuid.UUID] = _uuid_pk()
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    exchange_name: Mapped[str] = mapped_column(String(50), nullable=False)
    encrypted_api_key: Mapped[str] = mapped_column(Text, nullable=False)
    encrypted_api_secret: Mapped[str] = mapped_column(Text, nullable=False)
    wrapped_data_key: Mapped[str] = mapped_column(Text, nullable=False)
    encryption_key_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rotated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    account: Mapped[Account] = relationship(back_populates="credentials")


class MarketRecord(Base, TimestampMixin):
    __tablename__ = "markets"

    id: Mapped[uuid.UUID] = _uuid_pk()
    exchange: Mapped[str] = mapped_column(String(50), nullable=False)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    exchange_symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    base_currency: Mapped[str] = mapped_column(String(20), nullable=False)
    target_currency: Mapped[str] = mapped_column(String(20), nullable=False)
    min_quantity: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)
    max_quantity: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)
    min_notional: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    price_precision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quantity_precision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    step_size: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)
    order_types: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="unknown")
    extra: Mapped[dict] = mapped_column(JSON, default=dict)

    __table_args__ = (UniqueConstraint("exchange", "symbol", name="uq_markets_exchange_symbol"),)


class Candle(Base):
    """Hypertable candidate — partitioned on `time` via TimescaleDB when the
    extension is available (see alembic migration 0001)."""

    __tablename__ = "candles"

    time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    exchange: Mapped[str] = mapped_column(String(50), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(50), primary_key=True)
    interval: Mapped[str] = mapped_column(String(10), primary_key=True)
    open: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    high: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    low: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    close: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    volume: Mapped[Decimal] = mapped_column(QUANTITY, default=0)


class TickerSnapshot(Base):
    """Periodic *sampled* ticker snapshots (not one row per tick — the live
    value lives in Redis; see DECISIONS.md ADR-010 for the retention
    reasoning). Used for spread/volume history charting only."""

    __tablename__ = "ticker_snapshots"

    time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    exchange: Mapped[str] = mapped_column(String(50), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(50), primary_key=True)
    last_price: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    bid: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    ask: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    volume_24h: Mapped[Decimal | None] = mapped_column(QUANTITY, nullable=True)


class MarketTrade(Base):
    """Raw trade prints, bounded by an aggressive retention policy (task spec
    §"Database Storage"; DATABASE.md §4 `ticks` reasoning applies here)."""

    __tablename__ = "market_trades"

    id: Mapped[uuid.UUID] = _uuid_pk()
    time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    exchange: Mapped[str] = mapped_column(String(50), nullable=False)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    trade_id: Mapped[str] = mapped_column(String(100), nullable=False)
    price: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    side: Mapped[str] = mapped_column(String(10), default="unknown")

    __table_args__ = (
        UniqueConstraint(
            "exchange", "symbol", "trade_id", name="uq_market_trades_exchange_symbol_trade_id"
        ),
        Index("ix_market_trades_symbol_time", "exchange", "symbol", "time"),
    )


class OrderBookSnapshot(Base):
    """Periodic sampled depth snapshots (top-N levels as JSON), not a row per
    WebSocket update — see market_data_service.py for the sampling cadence."""

    __tablename__ = "order_book_snapshots"

    id: Mapped[uuid.UUID] = _uuid_pk()
    time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    exchange: Mapped[str] = mapped_column(String(50), nullable=False)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    bids: Mapped[list] = mapped_column(JSON, nullable=False)
    asks: Mapped[list] = mapped_column(JSON, nullable=False)
    sequence: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (Index("ix_order_book_snapshots_symbol_time", "exchange", "symbol", "time"),)


class IngestionStatus(Base, TimestampMixin):
    """Historical backfill job bookkeeping — resumable, dedup-safe (task spec
    §"Historical Data")."""

    __tablename__ = "ingestion_status"

    id: Mapped[uuid.UUID] = _uuid_pk()
    exchange: Mapped[str] = mapped_column(String(50), nullable=False)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False)
    mode: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # backfill|incremental|scheduled|manual
    status: Mapped[str] = mapped_column(
        String(20), default="pending"
    )  # pending|running|completed|failed|paused
    range_start: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    range_end: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cursor: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    candles_ingested: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "exchange", "symbol", "interval", "mode", name="uq_ingestion_status_target"
        ),
    )


class ConnectionEvent(Base):
    """Append-only connection/health event log (connect, disconnect,
    reconnect, rate-limit, circuit-breaker trip, resync)."""

    __tablename__ = "connection_events"

    id: Mapped[uuid.UUID] = _uuid_pk()
    time: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    exchange: Mapped[str] = mapped_column(String(50), nullable=False)
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (Index("ix_connection_events_exchange_time", "exchange", "time"),)


class DataValidationFailure(Base):
    """Quarantine log for rejected/invalid inbound market data (task spec
    §"Data Quality")."""

    __tablename__ = "data_validation_failures"

    id: Mapped[uuid.UUID] = _uuid_pk()
    time: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    exchange: Mapped[str] = mapped_column(String(50), nullable=False)
    symbol: Mapped[str | None] = mapped_column(String(50), nullable=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False)  # rest|websocket
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    raw_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)


# ============================================================================
# Phase 5 — Demo Trading Engine, Market Replay, Backtesting Foundation
# ============================================================================
#
# Asset holdings are represented exactly once, by `demo_positions` — there is
# no separate "asset balance" table (`app/portfolio/__init__.py` docstring);
# `demo_wallets` only ever holds base-currency cash. Domain-layer IDs
# (`app.domain.trading.new_id()`, a uuid4 hex string) round-trip losslessly
# through `uuid.UUID(hex=...)`/`.hex` at this persistence boundary — see
# `app/db/repository.py`.


class DemoAccount(Base, TimestampMixin):
    """A fully isolated paper-trading account (task spec §"Demo Account").
    Never touches real CoinDCX funds — see SECURITY.md and
    `tests/security/test_no_live_execution.py`."""

    __tablename__ = "demo_accounts"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    exchange_name: Mapped[str] = mapped_column(String(50), default="coindcx")
    base_currency: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|reset

    initial_capital: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    max_capital: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    max_position_size_pct: Mapped[Decimal] = mapped_column(PRICE, default=Decimal("20"))
    max_open_positions: Mapped[int] = mapped_column(Integer, default=10)
    max_capital_deployed_pct: Mapped[Decimal] = mapped_column(PRICE, default=Decimal("100"))

    maker_fee_bps: Mapped[Decimal] = mapped_column(PRICE, default=Decimal("10"))
    taker_fee_bps: Mapped[Decimal] = mapped_column(PRICE, default=Decimal("10"))
    slippage_model: Mapped[str] = mapped_column(String(50), default="fixed_percentage")
    slippage_config: Mapped[dict] = mapped_column(JSON, default=dict)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    latency_jitter_ms: Mapped[int] = mapped_column(Integer, default=0)

    reset_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_demo_accounts_user_id", "user_id"),)


class DemoWallet(Base, TimestampMixin):
    """Cash accounting only — see module note above on asset holdings living
    in `demo_positions` instead of a duplicate balances table."""

    __tablename__ = "demo_wallets"

    id: Mapped[uuid.UUID] = _uuid_pk()
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("demo_accounts.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    available_balance: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    locked_balance: Mapped[Decimal] = mapped_column(PRICE, default=Decimal(0))
    realized_pnl_total: Mapped[Decimal] = mapped_column(PRICE, default=Decimal(0))
    fees_paid_total: Mapped[Decimal] = mapped_column(PRICE, default=Decimal(0))


class DemoOrder(Base):
    """Mirrors `app.domain.trading.Order` field-for-field (task spec
    §"Order System")."""

    __tablename__ = "demo_orders"

    id: Mapped[uuid.UUID] = mapped_column(SAUuid(as_uuid=True), primary_key=True)
    client_order_id: Mapped[uuid.UUID] = mapped_column(SAUuid(as_uuid=True), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("demo_accounts.id", ondelete="CASCADE"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    order_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)

    requested_quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    price: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    stop_price: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    trailing_stop: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    filled_quantity: Mapped[Decimal] = mapped_column(QUANTITY, default=Decimal(0))
    average_fill_price: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    fees: Mapped[Decimal] = mapped_column(PRICE, default=Decimal(0))
    slippage_cost: Mapped[Decimal] = mapped_column(PRICE, default=Decimal(0))

    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    submitted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    filled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    execution_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    strategy_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    signal_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    risk_decision_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        Index("ix_demo_orders_account_symbol_status", "account_id", "symbol", "status"),
    )


class DemoFill(Base):
    __tablename__ = "demo_fills"

    id: Mapped[uuid.UUID] = _uuid_pk()
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("demo_orders.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("demo_accounts.id", ondelete="CASCADE"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    price: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    fee: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    slippage: Mapped[Decimal] = mapped_column(PRICE, default=Decimal(0))
    bid: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    ask: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    mid: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    spread: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    spread_pct: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    liquidity_source: Mapped[str] = mapped_column(String(30), default="orderbook")
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    executed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    __table_args__ = (Index("ix_demo_fills_order_id", "order_id"),)


class DemoPosition(Base):
    __tablename__ = "demo_positions"

    id: Mapped[uuid.UUID] = _uuid_pk()
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("demo_accounts.id", ondelete="CASCADE"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, default=Decimal(0))
    average_entry_price: Mapped[Decimal] = mapped_column(PRICE, default=Decimal(0))
    realized_pnl: Mapped[Decimal] = mapped_column(PRICE, default=Decimal(0))
    fees_paid: Mapped[Decimal] = mapped_column(PRICE, default=Decimal(0))
    opened_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        UniqueConstraint("account_id", "symbol", name="uq_demo_positions_account_symbol"),
    )


class DemoTrade(Base):
    """Trade journal entry for demo-mode round-trip (or partial-close)
    trades (task spec §"Trade Journal")."""

    __tablename__ = "demo_trades"

    id: Mapped[uuid.UUID] = _uuid_pk()
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("demo_accounts.id", ondelete="CASCADE"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    order_type: Mapped[str] = mapped_column(String(20), nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    exit_price: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    gross_pnl: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    fees: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    slippage: Mapped[Decimal] = mapped_column(PRICE, default=Decimal(0))
    net_pnl: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    strategy_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    signal_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str] = mapped_column(String(50), default="position_closed")
    market_conditions: Mapped[dict] = mapped_column(JSON, default=dict)
    risk_config: Mapped[dict] = mapped_column(JSON, default=dict)
    execution_details: Mapped[dict] = mapped_column(JSON, default=dict)

    __table_args__ = (Index("ix_demo_trades_account_closed_at", "account_id", "closed_at"),)


class DemoPortfolioSnapshot(Base):
    """Equity-curve time series for a demo account (task spec §"Demo
    Wallet": "Portfolio value")."""

    __tablename__ = "demo_portfolio_snapshots"

    id: Mapped[uuid.UUID] = _uuid_pk()
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("demo_accounts.id", ondelete="CASCADE"), nullable=False
    )
    time: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    cash_value: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    asset_value: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    portfolio_value: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    unrealized_pnl: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    realized_pnl: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    fees_paid_total: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    total_return: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    return_pct: Mapped[Decimal] = mapped_column(PRICE, nullable=False)

    __table_args__ = (Index("ix_demo_portfolio_snapshots_account_time", "account_id", "time"),)


class Backtest(Base):
    """One backtest run's configuration + summary results + reproducibility
    metadata (task spec §"Reproducibility")."""

    __tablename__ = "backtests"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False)
    exchange: Mapped[str] = mapped_column(String(50), default="coindcx")
    base_currency: Mapped[str] = mapped_column(String(20), default="USDT")
    start_time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    initial_capital: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    final_capital: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="pending"
    )  # pending|running|completed|failed|no_data
    config: Mapped[dict] = mapped_column(JSON, default=dict)

    dataset_version: Mapped[str] = mapped_column(String(50), default="candles-v1")
    strategy_version: Mapped[str] = mapped_column(String(50), default="none")
    config_version: Mapped[str] = mapped_column(String(50), default="v1")
    fee_model_version: Mapped[str] = mapped_column(String(50), default="v1")
    slippage_model_version: Mapped[str] = mapped_column(String(50), default="v1")
    execution_model_version: Mapped[str] = mapped_column(String(50), default="v1")
    software_version: Mapped[str] = mapped_column(String(50), default="v1")

    total_return_pct: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    max_drawdown_pct: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    sharpe_ratio: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    sortino_ratio: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    calmar_ratio: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    win_rate: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    profit_factor: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    num_trades: Mapped[int] = mapped_column(Integer, default=0)
    warnings: Mapped[list] = mapped_column(JSON, default=list)

    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_backtests_user_id_created_at", "user_id", "created_at"),)


class BacktestTrade(Base):
    """Same shape as `DemoTrade`, scoped to a backtest run instead of a live
    demo account — kept as a separate table (not a shared `trades` table
    with a nullable dual-FK) so `account_id`/`backtest_id` foreign-key
    integrity stays enforced at the DB level for both contexts."""

    __tablename__ = "backtest_trades"

    id: Mapped[uuid.UUID] = _uuid_pk()
    backtest_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("backtests.id", ondelete="CASCADE"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    order_type: Mapped[str] = mapped_column(String(20), nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    exit_price: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    gross_pnl: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    fees: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    slippage: Mapped[Decimal] = mapped_column(PRICE, default=Decimal(0))
    net_pnl: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    strategy_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    signal_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str] = mapped_column(String(50), default="position_closed")
    market_conditions: Mapped[dict] = mapped_column(JSON, default=dict)
    risk_config: Mapped[dict] = mapped_column(JSON, default=dict)
    execution_details: Mapped[dict] = mapped_column(JSON, default=dict)

    __table_args__ = (Index("ix_backtest_trades_backtest_id", "backtest_id"),)


class BacktestEquityPoint(Base):
    """Equity-curve time series for a completed backtest (task spec
    §"Backtest Results": "Equity curve")."""

    __tablename__ = "backtest_equity_points"

    id: Mapped[uuid.UUID] = _uuid_pk()
    backtest_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("backtests.id", ondelete="CASCADE"), nullable=False
    )
    time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    portfolio_value: Mapped[Decimal] = mapped_column(PRICE, nullable=False)

    __table_args__ = (Index("ix_backtest_equity_points_backtest_time", "backtest_id", "time"),)


class MarketReplaySession(Base, TimestampMixin):
    """Play/pause/speed-controlled replay session state (task spec
    §"Market Replay", §"Replay Speed") — persisted so a session survives an
    application restart mid-replay (task spec §"Recovery")."""

    __tablename__ = "market_replay_sessions"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    demo_account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("demo_accounts.id", ondelete="CASCADE"), nullable=True
    )
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False)
    exchange: Mapped[str] = mapped_column(String(50), default="coindcx")
    start_time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    initial_capital: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    speed: Mapped[str] = mapped_column(String(10), default="paused")
    status: Mapped[str] = mapped_column(String(20), default="paused")  # paused|running|completed
    cursor_index: Mapped[int] = mapped_column(Integer, default=0)

    __table_args__ = (Index("ix_market_replay_sessions_user_id", "user_id"),)


class ExecutionEvent(Base):
    """Append-only execution/audit event log (task spec §"Event System" /
    §"Database": ExecutionEvent). Distinct from the in-process `EventBus`
    (`app/events/bus.py`) — this table is the durable record; the bus is
    for same-request side effects only."""

    __tablename__ = "execution_events"

    id: Mapped[uuid.UUID] = _uuid_pk()
    time: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("demo_accounts.id", ondelete="CASCADE"), nullable=True
    )
    backtest_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("backtests.id", ondelete="CASCADE"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)

    __table_args__ = (Index("ix_execution_events_account_time", "account_id", "time"),)


class ForecastRecord(Base):
    """Persisted `app.forecasting.schema.Forecast` (Phase 8 — Forecasting).
    `steps`/`warnings` are stored as compact JSON (a handful of
    (timestamp, value, interval) tuples per forecast, not a raw tensor —
    task spec §"Forecast Storage": "Do NOT unnecessarily store huge raw
    tensors"). Reproducibility metadata (model/library versions, feature
    version, input timestamp) is column-level so it's queryable without
    parsing JSON."""

    __tablename__ = "forecasts"

    id: Mapped[uuid.UUID] = _uuid_pk()
    forecast_id: Mapped[str] = mapped_column(String(36), unique=True, nullable=False)
    market: Mapped[str] = mapped_column(String(50), nullable=False)
    generated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    horizon: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)

    model_id: Mapped[str] = mapped_column(String(100), nullable=False)
    model_version: Mapped[str] = mapped_column(String(100), nullable=False)
    model_library_version: Mapped[str] = mapped_column(String(50), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(20), default="v1")

    input_data_timestamp: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    inference_latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_observed_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    expected_return_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    uncertainty_score: Mapped[float | None] = mapped_column(Float, nullable=True)

    steps: Mapped[list] = mapped_column(JSON, default=list)
    warnings: Mapped[list] = mapped_column(JSON, default=list)

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_forecasts_market_generated_at", "market", "generated_at"),
        Index("ix_forecasts_model_id", "model_id"),
    )


class ForecastEvaluation(Base):
    """Realized-outcome comparison for a stored forecast, recorded once the
    target time has actually passed (task spec §"Forecast Visualization":
    "Actual future price after it becomes available"). Never fabricated
    before the outcome is known — see `app/forecasting/evaluation.py`."""

    __tablename__ = "forecast_evaluations"

    id: Mapped[uuid.UUID] = _uuid_pk()
    forecast_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("forecasts.forecast_id", ondelete="CASCADE"), nullable=False
    )
    evaluated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    target_time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    predicted_value: Mapped[float] = mapped_column(Float, nullable=False)
    actual_value: Mapped[float] = mapped_column(Float, nullable=False)
    absolute_error: Mapped[float] = mapped_column(Float, nullable=False)
    direction_correct: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    within_prediction_interval: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    __table_args__ = (Index("ix_forecast_evaluations_forecast_id", "forecast_id"),)


# ---------------------------------------------------------------------------
# Phase 11 (ROADMAP.md numbering) — Forward Testing / Paper Trading.
#
# A ForwardTestSession wraps a DEMO-ONLY `TradingOrchestrator`-style loop
# (see app/forward_testing/) with durable, restart-recoverable state — the
# one genuine gap TradingOrchestrator's own in-process-only bot registry has
# (docs/autonomous-demo.md §16 "no crash-recovery ... bot must be re-created
# after a restart"). Every table below is additive; nothing here changes the
# existing demo_* schema, which remains the source of truth for portfolio
# state (a forward-test session trades through its own `demo_accounts` row
# like any other bot).
# ---------------------------------------------------------------------------


class ForwardTestSession(Base, TimestampMixin):
    """One forward-test run: immutable configuration snapshot + mutable
    lifecycle/status. See docs/forward-testing.md for the full state
    machine and safety model."""

    __tablename__ = "forward_test_sessions"

    id: Mapped[uuid.UUID] = _uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    demo_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("demo_accounts.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="CREATED", nullable=False)
    # CREATED|RUNNING|PAUSED|STOPPED|COMPLETED|FAILED|HALTED

    strategy_ids: Mapped[list] = mapped_column(JSON, default=list)
    strategy_version: Mapped[str] = mapped_column(String(50), default="v1")
    markets: Mapped[list] = mapped_column(JSON, default=list)
    timeframes: Mapped[list] = mapped_column(JSON, default=list)

    use_forecast: Mapped[bool] = mapped_column(Boolean, default=True)
    forecast_model_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    forecast_version: Mapped[str | None] = mapped_column(String(50), nullable=True)

    use_ai_advisory: Mapped[bool] = mapped_column(Boolean, default=False)
    llm_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    llm_prompt_version: Mapped[str | None] = mapped_column(String(50), nullable=True)

    risk_configuration_version: Mapped[int] = mapped_column(Integer, default=1)
    risk_configuration_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)

    starting_capital: Mapped[Decimal] = mapped_column(PRICE, nullable=False)

    # Full immutable snapshot recorded at start (task spec "CONFIGURATION
    # SNAPSHOT" / "EXPERIMENT IMMUTABILITY") — git commit, strategy/forecast/
    # LLM/risk/execution config, dataset/data source. Never mutated after
    # `status` first transitions to RUNNING.
    config_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    git_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)

    baseline_backtest_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("backtests.id", ondelete="SET NULL"), nullable=True
    )

    # NORMAL|WATCH|DEGRADED|HALTED
    drift_state: Mapped[str] = mapped_column(String(20), default="NORMAL")
    # NORMAL|WARNING|CRITICAL
    reconciliation_state: Mapped[str] = mapped_column(String(20), default="NORMAL")

    start_time: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_time: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stop_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_by: Mapped[str] = mapped_column(String(100), default="system")

    __table_args__ = (Index("ix_forward_test_sessions_user_status", "user_id", "status"),)


class ForwardTestDecision(Base):
    """One row per `DecisionPipeline.evaluate()` call (or forward-testing
    -specific pre-check short-circuit) made within a session — the
    Decision -> Outcome link the task spec requires, richer/more queryable
    than the generic `execution_events` blob `DecisionPipeline` already
    writes to (kept, not replaced — see docs/forward-testing.md)."""

    __tablename__ = "forward_test_decisions"

    id: Mapped[uuid.UUID] = _uuid_pk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("forward_test_sessions.id", ondelete="CASCADE"), nullable=False
    )
    decision_id: Mapped[str] = mapped_column(String(36), nullable=False)
    market: Mapped[str] = mapped_column(String(50), nullable=False)
    timeframe: Mapped[str | None] = mapped_column(String(10), nullable=True)
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    strategy_version: Mapped[str] = mapped_column(String(50), default="v1")

    outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    # NO_TRADE|HOLD|RISK_REJECT|RISK_APPROVED_EXECUTED|RISK_REDUCED_EXECUTED|
    # EXECUTION_FAILED|STALE_MARKET_DATA|INSUFFICIENT_CONFIDENCE|
    # LLM_UNAVAILABLE|FORECAST_UNAVAILABLE|MARKET_DATA_UNAVAILABLE|
    # DATABASE_UNAVAILABLE|RISK_ENGINE_UNAVAILABLE|DUPLICATE_SUPPRESSED
    reason: Mapped[str] = mapped_column(Text, default="")

    regime: Mapped[str | None] = mapped_column(String(30), nullable=True)
    forecast_direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    forecast_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    forecast_model_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    llm_stance: Mapped[str | None] = mapped_column(String(20), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    risk_status: Mapped[str | None] = mapped_column(String(20), nullable=True)

    order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    market_observation_at: Mapped[dt.datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decision_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    order_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fill_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    execution_latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)

    evidence: Mapped[dict] = mapped_column(JSON, default=dict)  # full audit payload reference

    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_ft_decisions_session_time", "session_id", "decision_at"),
        Index("ix_ft_decisions_session_outcome", "session_id", "outcome"),
    )


class ForwardTestMetricsSnapshot(Base):
    """Periodically-computed metrics for a session, scoped by window/market/
    strategy/regime (task spec "ROLLING METRICS" / "MARKET-BY-MARKET" /
    "STRATEGY PERFORMANCE" / "REGIME TRACKING") so results are never
    silently aggregated into one misleading number."""

    __tablename__ = "forward_test_metrics_snapshots"

    id: Mapped[uuid.UUID] = _uuid_pk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("forward_test_sessions.id", ondelete="CASCADE"), nullable=False
    )
    computed_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    window: Mapped[str] = mapped_column(String(20), nullable=False)  # all|24h|7d|30d|custom
    # session|market|strategy|regime
    scope_type: Mapped[str] = mapped_column(String(20), default="session")
    scope_value: Mapped[str | None] = mapped_column(String(64), nullable=True)

    sample_size: Mapped[int] = mapped_column(Integer, default=0)
    insufficient_sample: Mapped[bool] = mapped_column(Boolean, default=True)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)

    __table_args__ = (
        Index(
            "ix_ft_metrics_session_window_scope",
            "session_id",
            "window",
            "scope_type",
            "scope_value",
        ),
    )


class ForwardTestReconciliationRun(Base):
    """Periodic reconciliation result (task spec "RECONCILIATION")."""

    __tablename__ = "forward_test_reconciliation_runs"

    id: Mapped[uuid.UUID] = _uuid_pk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("forward_test_sessions.id", ondelete="CASCADE"), nullable=False
    )
    run_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False)  # NORMAL|WARNING|CRITICAL
    mismatches: Mapped[list] = mapped_column(JSON, default=list)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)

    __table_args__ = (Index("ix_ft_reconciliation_session_time", "session_id", "run_at"),)


class ForwardTestMarketDataEvent(Base):
    """Connection loss / gap / stale-data / reconnect log for a session's
    market-data feed (task spec "MARKET-DATA GAPS" — "do not silently hide
    gaps")."""

    __tablename__ = "forward_test_market_data_events"

    id: Mapped[uuid.UUID] = _uuid_pk()
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("forward_test_sessions.id", ondelete="CASCADE"), nullable=False
    )
    time: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    # GAP|STALE|RECONNECT|DISCONNECT
    event_type: Mapped[str] = mapped_column(String(30), nullable=False)
    symbol: Mapped[str | None] = mapped_column(String(50), nullable=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)

    __table_args__ = (Index("ix_ft_market_data_events_session_time", "session_id", "time"),)


class ForwardTestAlert(Base):
    """Dashboard-always-on alert log (mirrors the pattern documented for a
    future notifications table in DATABASE.md §3 `notifications` — scoped
    here to forward-testing sessions since no platform-wide AlertService
    exists yet in this trunk, see DECISIONS.md)."""

    __tablename__ = "forward_test_alerts"

    id: Mapped[uuid.UUID] = _uuid_pk()
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("forward_test_sessions.id", ondelete="CASCADE"), nullable=True
    )
    severity: Mapped[str] = mapped_column(String(20), nullable=False)  # INFO|WARNING|CRITICAL
    alert_type: Mapped[str] = mapped_column(String(50), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    __table_args__ = (Index("ix_ft_alerts_session_time", "session_id", "created_at"),)


class ReadinessEvidence(Base):
    """Per-gate readiness evaluation, with mandatory provenance (task spec
    "EVIDENCE PROVENANCE") — never a bare pass/fail. `subject_type` is
    always "forward_test_session" today; kept generic since a future
    evidence source (e.g. a second forward-test session for comparison)
    would reuse this table rather than a new one."""

    __tablename__ = "readiness_evidence"

    id: Mapped[uuid.UUID] = _uuid_pk()
    subject_type: Mapped[str] = mapped_column(String(30), default="forward_test_session")
    subject_id: Mapped[uuid.UUID] = mapped_column(SAUuid(as_uuid=True), nullable=False)
    gate_id: Mapped[str] = mapped_column(String(50), nullable=False)
    # PASS|WATCH|FAIL|INSUFFICIENT_EVIDENCE
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    source: Mapped[str] = mapped_column(String(100), nullable=False)
    source_id: Mapped[str] = mapped_column(String(100), nullable=False)
    configuration_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    calculation_method: Mapped[str] = mapped_column(Text, nullable=False)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    evaluated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    __table_args__ = (
        Index("ix_readiness_evidence_subject", "subject_type", "subject_id", "gate_id"),
    )


# --- Phase 11 — Quantitative Research & Evaluation Laboratory --------------
#
# See `app/research/` and `docs/research-lab.md`. Reuses every table above
# (candles for market data, `Backtest`/`BacktestTrade` are NOT reused
# directly — an experiment's runs are their own rows below, deliberately
# separate from ad-hoc `/api/v1/backtests` runs, since an experiment run
# carries research-specific provenance (variant, dataset version, warnings)
# that a plain backtest row doesn't model) — see DECISIONS.md ADR-032.


class DatasetVersion(Base):
    """One identified, versioned market-data slice (task spec §"Data
    Versioning"). Immutable once created — a new coverage snapshot for the
    same market/interval/period is a new row, never an update."""

    __tablename__ = "dataset_versions"

    id: Mapped[uuid.UUID] = _uuid_pk()
    version: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    exchange: Mapped[str] = mapped_column(String(50), nullable=False)
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False)
    start_time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    candle_count: Mapped[int] = mapped_column(Integer, default=0)
    coverage_pct: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    gap_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0)
    source: Mapped[str] = mapped_column(Text, default="")
    cleaning_method: Mapped[str] = mapped_column(Text, default="none")
    timezone: Mapped[str] = mapped_column(String(20), default="UTC")
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    __table_args__ = (Index("ix_dataset_versions_market", "exchange", "symbol", "interval"),)


class Experiment(Base):
    """One experiment (task spec §"Experiment Registry"/"Experiment
    Immutability"): `config` is persisted verbatim at creation time and
    never mutated — a config change is always a new `Experiment` row, never
    an in-place edit (`app/research/runner.py` enforces this)."""

    __tablename__ = "experiments"

    id: Mapped[uuid.UUID] = _uuid_pk()
    experiment_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    config_fingerprint: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="SET NULL"), nullable=True
    )
    # PENDING|RUNNING|COMPLETED|FAILED|INSUFFICIENT_SAMPLE|PRODUCTION_CANDIDATE|REJECTED
    status: Mapped[str] = mapped_column(String(30), default="PENDING")
    git_commit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    software_version: Mapped[str] = mapped_column(String(20), default="v1")
    # Denormalized copy of `config["strategy"]["strategy_id"]` (Phase 12) —
    # indexed so the Readiness Engine / forward-test-evidence bridge can find
    # experiments backing a given strategy without a cross-DB-backend JSON
    # path query. Never the source of truth — `config` is.
    strategy_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    started_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    __table_args__ = (Index("ix_experiments_user_id", "user_id"),)


class ExperimentRun(Base):
    """One (experiment, run_type, variant[, window]) execution — a single
    experiment fans out into many runs (one per ablation variant, one per
    walk-forward window, one per sensitivity sweep point)."""

    __tablename__ = "experiment_runs"

    id: Mapped[uuid.UUID] = _uuid_pk()
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False
    )
    # backtest|walk_forward_window|ablation_variant|sensitivity_point|monte_carlo|bootstrap
    run_type: Mapped[str] = mapped_column(String(30), nullable=False)
    variant: Mapped[str | None] = mapped_column(String(30), nullable=True)
    window_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    parameter_label: Mapped[str | None] = mapped_column(String(100), nullable=True)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="completed")  # completed|no_data|failed
    final_capital: Mapped[Decimal | None] = mapped_column(PRICE, nullable=True)
    num_trades: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    completed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (Index("ix_experiment_runs_experiment_id", "experiment_id"),)


class ExperimentMetric(Base):
    """One named metric value for one run — deliberately a narrow
    (run, name) -> value table rather than dozens of nullable columns, so
    adding a new metric (tail risk, trade distribution, ...) never requires
    a migration. `is_available=False` mirrors `app.backtesting.metrics`'s
    "label unavailable, never fabricate" rule."""

    __tablename__ = "experiment_metrics"

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiment_runs.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    is_available: Mapped[bool] = mapped_column(Boolean, default=True)
    unavailable_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (Index("ix_experiment_metrics_run_id", "run_id"),)


class ExperimentTrade(Base):
    """Same shape as `BacktestTrade`/`DemoTrade`, scoped by `run_id` — kept
    separate rather than adding a nullable `run_id` to `backtest_trades` so
    referential integrity is enforced at the DB level for both contexts
    (same pattern `DATABASE.md` §3.2 already uses for `backtest_trades` vs.
    `demo_trades`)."""

    __tablename__ = "experiment_trades"

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiment_runs.id", ondelete="CASCADE"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(50), nullable=False)
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    order_type: Mapped[str] = mapped_column(String(20), nullable=False)
    entry_price: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    exit_price: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(QUANTITY, nullable=False)
    gross_pnl: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    fees: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    slippage: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    net_pnl: Mapped[Decimal] = mapped_column(PRICE, nullable=False)
    opened_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    closed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str] = mapped_column(String(30), default="position_closed")

    __table_args__ = (Index("ix_experiment_trades_run_id", "run_id"),)


class ExperimentEquityPoint(Base):
    """Equity-curve time series for one run — same shape as
    `BacktestEquityPoint`, scoped by `run_id`."""

    __tablename__ = "experiment_equity_points"

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiment_runs.id", ondelete="CASCADE"), nullable=False
    )
    time: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    portfolio_value: Mapped[Decimal] = mapped_column(PRICE, nullable=False)

    __table_args__ = (Index("ix_experiment_equity_points_run_id", "run_id"),)


class ExperimentWarning(Base):
    """One research warning (task spec §"Research Warnings") — never
    deleted, never hidden (task spec §"Multiple Testing Warning": "Do not
    hide unsuccessful experiments")."""

    __tablename__ = "experiment_warnings"

    id: Mapped[uuid.UUID] = _uuid_pk()
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("experiment_runs.id", ondelete="CASCADE"), nullable=True
    )
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    __table_args__ = (Index("ix_experiment_warnings_experiment_id", "experiment_id"),)


class ExperimentArtifact(Base):
    """A generated report export (task spec §"Reporting"). `content` stores
    the rendered text inline (JSON/CSV/HTML are all text) — this platform
    has no object storage (S3/MinIO) implemented yet (`ARCHITECTURE.md`
    §"Object Storage" remains a target, not built — see `CLAUDE.md` §9),
    so inline storage is a deliberate, documented interim choice rather
    than a silently-skipped requirement; revisit if report sizes ever
    become a real problem."""

    __tablename__ = "experiment_artifacts"

    id: Mapped[uuid.UUID] = _uuid_pk()
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("experiment_runs.id", ondelete="CASCADE"), nullable=True
    )
    artifact_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # report_json|report_csv|report_html
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    __table_args__ = (Index("ix_experiment_artifacts_experiment_id", "experiment_id"),)


# --- Phase 12 — Strategy Candidate / Human-Approval Workflow ---------------
#
# The *only* permitted path from a research result to something a demo bot
# could actually run (task spec §"Research -> Demo"): Research result ->
# Candidate -> Human Review -> Explicit Approval -> Versioned demo
# configuration. Nothing in `app/research/` ever sets `status =
# APPROVED_FOR_DEMO` itself — see `app/research/candidates.py` and
# `tests/security/test_research_isolation.py::test_no_automatic_promotion`.


class StrategyCandidate(Base, TimestampMixin):
    """A configuration that *may* be promoted for demo use — never
    automatically. One candidate references exactly one backing
    `Experiment`; a strategy can have many candidates over time (one per
    review round)."""

    __tablename__ = "strategy_candidates"

    id: Mapped[uuid.UUID] = _uuid_pk()
    experiment_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("experiments.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    # RESEARCH|CANDIDATE|REVIEW_REQUIRED|REJECTED|APPROVED_FOR_DEMO|DEPRECATED
    status: Mapped[str] = mapped_column(String(30), default="RESEARCH", nullable=False)
    # Immutable copy of the backing experiment's config at candidate-creation
    # time — a later edit to the experiment (there isn't one; experiments
    # are immutable too) or a newer experiment for the same strategy never
    # silently changes what this candidate actually represents.
    config_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    # Ablation/baseline/regime/robustness findings backing this candidate —
    # a snapshot of the evidence a reviewer saw, not a live query, so the
    # review record stays meaningful even after newer experiments run.
    evidence_summary: Mapped[dict] = mapped_column(JSON, default=dict)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_notes: Mapped[str] = mapped_column(Text, default="")

    __table_args__ = (
        Index("ix_strategy_candidates_experiment_id", "experiment_id"),
        Index("ix_strategy_candidates_user_status", "user_id", "status"),
    )


class SystemHeartbeat(Base):
    """Durable heartbeat row (task spec §"HEARTBEAT": "Persist bot heartbeat
    periodically ... timestamp, bot ID, process ID, version, status, last
    processed event"). One row per beat, append-only — `app/ops/heartbeat.py`
    writes the latest and prunes old ones per `retention_max_rows`. Distinct
    from `app/ops/state.py`'s in-memory `SystemStateService`, which is the
    fast-path read for gating new order placement; this table is the durable
    record `/health/detailed` and a restart can read back."""

    __tablename__ = "system_heartbeats"

    id: Mapped[uuid.UUID] = _uuid_pk()
    recorded_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    bot_id: Mapped[str] = mapped_column(String(100), nullable=False)
    process_id: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    last_processed_event: Mapped[str | None] = mapped_column(String(200), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)

    __table_args__ = (Index("ix_system_heartbeats_bot_id_recorded_at", "bot_id", "recorded_at"),)


class AlertEvent(Base):
    """Persisted alert log (task spec §"ALERTING"/"CRITICAL ALERTS") —
    dashboard-visible history of every alert `app/ops/alerts.py::AlertService`
    emitted, independent of whether the optional webhook adapter is
    configured or reachable."""

    __tablename__ = "alert_events"

    id: Mapped[uuid.UUID] = _uuid_pk()
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    context: Mapped[dict] = mapped_column(JSON, default=dict)
    delivered_webhook: Mapped[bool] = mapped_column(Boolean, default=False)

    __table_args__ = (Index("ix_alert_events_created_at", "created_at"),)
