"""High-volume time-series data: OHLCV candles and order book snapshots.

Both tables are declared as native PostgreSQL RANGE-partitioned tables
(partitioned on `time`), so they scale to hundreds of millions of rows
without a single unbounded index. TimescaleDB is the eventual target
(ARCHITECTURE.md §6, DATABASE.md §1) — when the extension is available,
`SELECT create_hypertable('candles', 'time', migrate_data => true)` converts
this same table in place; until then, plain declarative partitioning gives
the same query-pruning and retention-drop benefits with zero extra
dependencies. See DECISIONS.md ADR-011 and `alembic/versions` for the
partition-creation migration.

Neither table uses a surrogate `id` — the natural composite key already
uniquely identifies a row and must include the partition column (`time`)
per PostgreSQL's partitioning requirements, so a surrogate key would be
redundant. Documented exception to the `id` PK convention, same as
`user_roles`.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Numeric, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base

VALID_INTERVALS = ("1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w")


class Candle(Base):
    """OHLCV data, one row per (market, interval, time)."""

    __tablename__ = "candles"
    __table_args__ = (
        CheckConstraint(f"interval IN {VALID_INTERVALS}", name="interval_valid_value"),
        CheckConstraint("high >= low", name="high_gte_low"),
        CheckConstraint("high >= open", name="high_gte_open"),
        CheckConstraint("high >= close", name="high_gte_close"),
        CheckConstraint("low <= open", name="low_lte_open"),
        CheckConstraint("low <= close", name="low_lte_close"),
        CheckConstraint("volume >= 0", name="volume_non_negative"),
        {"postgresql_partition_by": "RANGE (time)"},
    )

    market_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("markets.id"), primary_key=True
    )
    interval: Mapped[str] = mapped_column(String(5), primary_key=True)
    time: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    open: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    high: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    low: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    close: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    volume: Mapped[float] = mapped_column(Numeric(28, 10), nullable=False)
    quote_volume: Mapped[float | None] = mapped_column(Numeric(28, 10))
    trade_count: Mapped[int | None]


class OrderBookSnapshot(Base):
    """Point-in-time order book depth snapshot for a market."""

    __tablename__ = "order_book_snapshots"
    __table_args__ = ({"postgresql_partition_by": "RANGE (time)"},)

    market_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("markets.id"), primary_key=True
    )
    time: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    sequence: Mapped[int] = mapped_column(primary_key=True)
    bids: Mapped[dict] = mapped_column(JSONB, nullable=False)
    asks: Mapped[dict] = mapped_column(JSONB, nullable=False)
