"""Phase 4 initial schema: minimal users/accounts + exchange credentials +
market data tables (markets, candles, ticker_snapshots, market_trades,
order_book_snapshots, ingestion_status, connection_events,
data_validation_failures).

Revision ID: 0001
Revises:
Create Date: 2026-08-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

PRICE = sa.Numeric(38, 18)
QUANTITY = sa.Numeric(38, 18)


def _has_timescaledb() -> bool:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return False
    result = bind.execute(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'timescaledb'"))
    return result.first() is not None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("exchange_name", sa.String(50), nullable=False),
        sa.Column("display_name", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_accounts_user_id_exchange", "accounts", ["user_id", "exchange_name"])

    op.create_table(
        "exchange_credentials",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("exchange_name", sa.String(50), nullable=False),
        sa.Column("encrypted_api_key", sa.Text(), nullable=False),
        sa.Column("encrypted_api_secret", sa.Text(), nullable=False),
        sa.Column("wrapped_data_key", sa.Text(), nullable=False),
        sa.Column("encryption_key_id", sa.String(64), nullable=False),
        sa.Column("rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "markets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("exchange_symbol", sa.String(50), nullable=False),
        sa.Column("base_currency", sa.String(20), nullable=False),
        sa.Column("target_currency", sa.String(20), nullable=False),
        sa.Column("min_quantity", QUANTITY, nullable=True),
        sa.Column("max_quantity", QUANTITY, nullable=True),
        sa.Column("min_notional", PRICE, nullable=True),
        sa.Column("price_precision", sa.Integer(), nullable=True),
        sa.Column("quantity_precision", sa.Integer(), nullable=True),
        sa.Column("step_size", QUANTITY, nullable=True),
        sa.Column("order_types", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("extra", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("exchange", "symbol", name="uq_markets_exchange_symbol"),
    )

    op.create_table(
        "candles",
        sa.Column("time", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("exchange", sa.String(50), primary_key=True),
        sa.Column("symbol", sa.String(50), primary_key=True),
        sa.Column("interval", sa.String(10), primary_key=True),
        sa.Column("open", PRICE, nullable=False),
        sa.Column("high", PRICE, nullable=False),
        sa.Column("low", PRICE, nullable=False),
        sa.Column("close", PRICE, nullable=False),
        sa.Column("volume", QUANTITY, nullable=False),
    )

    op.create_table(
        "ticker_snapshots",
        sa.Column("time", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("exchange", sa.String(50), primary_key=True),
        sa.Column("symbol", sa.String(50), primary_key=True),
        sa.Column("last_price", PRICE, nullable=False),
        sa.Column("bid", PRICE, nullable=True),
        sa.Column("ask", PRICE, nullable=True),
        sa.Column("volume_24h", QUANTITY, nullable=True),
    )

    op.create_table(
        "market_trades",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("trade_id", sa.String(100), nullable=False),
        sa.Column("price", PRICE, nullable=False),
        sa.Column("quantity", QUANTITY, nullable=False),
        sa.Column("side", sa.String(10), nullable=False),
        sa.UniqueConstraint(
            "exchange", "symbol", "trade_id", name="uq_market_trades_exchange_symbol_trade_id"
        ),
    )
    op.create_index("ix_market_trades_symbol_time", "market_trades", ["exchange", "symbol", "time"])

    op.create_table(
        "order_book_snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("bids", sa.JSON(), nullable=False),
        sa.Column("asks", sa.JSON(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=True),
    )
    op.create_index(
        "ix_order_book_snapshots_symbol_time",
        "order_book_snapshots",
        ["exchange", "symbol", "time"],
    )

    op.create_table(
        "ingestion_status",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("interval", sa.String(10), nullable=False),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("range_start", sa.DateTime(timezone=True), nullable=True),
        sa.Column("range_end", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cursor", sa.DateTime(timezone=True), nullable=True),
        sa.Column("candles_ingested", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "exchange", "symbol", "interval", "mode", name="uq_ingestion_status_target"
        ),
    )

    op.create_table(
        "connection_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
    )
    op.create_index("ix_connection_events_exchange_time", "connection_events", ["exchange", "time"])

    op.create_table(
        "data_validation_failures",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("symbol", sa.String(50), nullable=True),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("raw_payload", sa.JSON(), nullable=True),
    )

    # --- TimescaleDB hypertables (production Postgres only; silently skipped
    # when the extension isn't installed, e.g. local sqlite/plain-Postgres
    # dev/test runs — see DATABASE.md §8) ---
    if _has_timescaledb():
        for table, time_col in (
            ("candles", "time"),
            ("ticker_snapshots", "time"),
            ("market_trades", "time"),
            ("order_book_snapshots", "time"),
            ("connection_events", "time"),
        ):
            op.execute(
                sa.text(
                    f"SELECT create_hypertable('{table}', '{time_col}', if_not_exists => TRUE, migrate_data => TRUE)"
                )
            )
        # Retention policies (task spec §"Database Storage" — bounded, not
        # unbounded, high-frequency storage). Values documented in DATABASE.md.
        op.execute(
            sa.text(
                "SELECT add_retention_policy('market_trades', INTERVAL '90 days', if_not_exists => TRUE)"
            )
        )
        op.execute(
            sa.text(
                "SELECT add_retention_policy('order_book_snapshots', INTERVAL '30 days', if_not_exists => TRUE)"
            )
        )
        op.execute(
            sa.text(
                "SELECT add_retention_policy('ticker_snapshots', INTERVAL '30 days', if_not_exists => TRUE)"
            )
        )
        op.execute(
            sa.text(
                "SELECT add_retention_policy('connection_events', INTERVAL '180 days', if_not_exists => TRUE)"
            )
        )


def downgrade() -> None:
    op.drop_table("data_validation_failures")
    op.drop_index("ix_connection_events_exchange_time", table_name="connection_events")
    op.drop_table("connection_events")
    op.drop_table("ingestion_status")
    op.drop_index("ix_order_book_snapshots_symbol_time", table_name="order_book_snapshots")
    op.drop_table("order_book_snapshots")
    op.drop_index("ix_market_trades_symbol_time", table_name="market_trades")
    op.drop_table("market_trades")
    op.drop_table("ticker_snapshots")
    op.drop_table("candles")
    op.drop_table("markets")
    op.drop_table("exchange_credentials")
    op.drop_index("ix_accounts_user_id_exchange", table_name="accounts")
    op.drop_table("accounts")
    op.drop_table("users")
