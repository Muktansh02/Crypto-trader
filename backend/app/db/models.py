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
    DateTime,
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
