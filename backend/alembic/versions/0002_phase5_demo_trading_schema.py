"""Phase 5: demo trading engine, market replay, backtesting foundation
schema (demo_accounts, demo_wallets, demo_orders, demo_fills,
demo_positions, demo_trades, demo_portfolio_snapshots, backtests,
backtest_trades, backtest_equity_points, market_replay_sessions,
execution_events).

Revision ID: 0002
Revises: 0001
Create Date: 2026-08-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

PRICE = sa.Numeric(38, 18)
QUANTITY = sa.Numeric(38, 18)


def upgrade() -> None:
    op.create_table(
        "demo_accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("exchange_name", sa.String(50), nullable=False),
        sa.Column("base_currency", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("initial_capital", PRICE, nullable=False),
        sa.Column("max_capital", PRICE, nullable=True),
        sa.Column("max_position_size_pct", PRICE, nullable=False),
        sa.Column("max_open_positions", sa.Integer(), nullable=False),
        sa.Column("max_capital_deployed_pct", PRICE, nullable=False),
        sa.Column("maker_fee_bps", PRICE, nullable=False),
        sa.Column("taker_fee_bps", PRICE, nullable=False),
        sa.Column("slippage_model", sa.String(50), nullable=False),
        sa.Column("slippage_config", sa.JSON(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("latency_jitter_ms", sa.Integer(), nullable=False),
        sa.Column("reset_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_demo_accounts_user_id", "demo_accounts", ["user_id"])

    op.create_table(
        "demo_wallets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("demo_accounts.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("available_balance", PRICE, nullable=False),
        sa.Column("locked_balance", PRICE, nullable=False),
        sa.Column("realized_pnl_total", PRICE, nullable=False),
        sa.Column("fees_paid_total", PRICE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "demo_orders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("client_order_id", sa.Uuid(), nullable=False),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("demo_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("side", sa.String(10), nullable=False),
        sa.Column("order_type", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("requested_quantity", QUANTITY, nullable=False),
        sa.Column("price", PRICE, nullable=True),
        sa.Column("stop_price", PRICE, nullable=True),
        sa.Column("trailing_stop", sa.JSON(), nullable=True),
        sa.Column("filled_quantity", QUANTITY, nullable=False),
        sa.Column("average_fill_price", PRICE, nullable=True),
        sa.Column("fees", PRICE, nullable=False),
        sa.Column("slippage_cost", PRICE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("filled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("execution_reason", sa.Text(), nullable=True),
        sa.Column("strategy_id", sa.String(64), nullable=True),
        sa.Column("signal_id", sa.String(64), nullable=True),
        sa.Column("risk_decision_id", sa.String(64), nullable=True),
    )
    op.create_index(
        "ix_demo_orders_account_symbol_status", "demo_orders", ["account_id", "symbol", "status"]
    )

    op.create_table(
        "demo_fills",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "order_id",
            sa.Uuid(),
            sa.ForeignKey("demo_orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("demo_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("side", sa.String(10), nullable=False),
        sa.Column("quantity", QUANTITY, nullable=False),
        sa.Column("price", PRICE, nullable=False),
        sa.Column("fee", PRICE, nullable=False),
        sa.Column("slippage", PRICE, nullable=False),
        sa.Column("bid", PRICE, nullable=True),
        sa.Column("ask", PRICE, nullable=True),
        sa.Column("mid", PRICE, nullable=True),
        sa.Column("spread", PRICE, nullable=True),
        sa.Column("spread_pct", PRICE, nullable=True),
        sa.Column("liquidity_source", sa.String(30), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_demo_fills_order_id", "demo_fills", ["order_id"])

    op.create_table(
        "demo_positions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("demo_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("quantity", QUANTITY, nullable=False),
        sa.Column("average_entry_price", PRICE, nullable=False),
        sa.Column("realized_pnl", PRICE, nullable=False),
        sa.Column("fees_paid", PRICE, nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("account_id", "symbol", name="uq_demo_positions_account_symbol"),
    )

    op.create_table(
        "demo_trades",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("demo_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("side", sa.String(10), nullable=False),
        sa.Column("order_type", sa.String(20), nullable=False),
        sa.Column("entry_price", PRICE, nullable=False),
        sa.Column("exit_price", PRICE, nullable=False),
        sa.Column("quantity", QUANTITY, nullable=False),
        sa.Column("gross_pnl", PRICE, nullable=False),
        sa.Column("fees", PRICE, nullable=False),
        sa.Column("slippage", PRICE, nullable=False),
        sa.Column("net_pnl", PRICE, nullable=False),
        sa.Column("strategy_id", sa.String(64), nullable=True),
        sa.Column("signal_id", sa.String(64), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(50), nullable=False),
        sa.Column("market_conditions", sa.JSON(), nullable=False),
        sa.Column("risk_config", sa.JSON(), nullable=False),
        sa.Column("execution_details", sa.JSON(), nullable=False),
    )
    op.create_index("ix_demo_trades_account_closed_at", "demo_trades", ["account_id", "closed_at"])

    op.create_table(
        "demo_portfolio_snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("demo_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cash_value", PRICE, nullable=False),
        sa.Column("asset_value", PRICE, nullable=False),
        sa.Column("portfolio_value", PRICE, nullable=False),
        sa.Column("unrealized_pnl", PRICE, nullable=False),
        sa.Column("realized_pnl", PRICE, nullable=False),
        sa.Column("fees_paid_total", PRICE, nullable=False),
        sa.Column("total_return", PRICE, nullable=False),
        sa.Column("return_pct", PRICE, nullable=False),
    )
    op.create_index(
        "ix_demo_portfolio_snapshots_account_time",
        "demo_portfolio_snapshots",
        ["account_id", "time"],
    )

    op.create_table(
        "backtests",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("interval", sa.String(10), nullable=False),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("base_currency", sa.String(20), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("initial_capital", PRICE, nullable=False),
        sa.Column("final_capital", PRICE, nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("dataset_version", sa.String(50), nullable=False),
        sa.Column("strategy_version", sa.String(50), nullable=False),
        sa.Column("config_version", sa.String(50), nullable=False),
        sa.Column("fee_model_version", sa.String(50), nullable=False),
        sa.Column("slippage_model_version", sa.String(50), nullable=False),
        sa.Column("execution_model_version", sa.String(50), nullable=False),
        sa.Column("software_version", sa.String(50), nullable=False),
        sa.Column("total_return_pct", PRICE, nullable=True),
        sa.Column("max_drawdown_pct", PRICE, nullable=True),
        sa.Column("sharpe_ratio", PRICE, nullable=True),
        sa.Column("sortino_ratio", PRICE, nullable=True),
        sa.Column("calmar_ratio", PRICE, nullable=True),
        sa.Column("win_rate", PRICE, nullable=True),
        sa.Column("profit_factor", PRICE, nullable=True),
        sa.Column("num_trades", sa.Integer(), nullable=False),
        sa.Column("warnings", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_backtests_user_id_created_at", "backtests", ["user_id", "created_at"])

    op.create_table(
        "backtest_trades",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "backtest_id",
            sa.Uuid(),
            sa.ForeignKey("backtests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("side", sa.String(10), nullable=False),
        sa.Column("order_type", sa.String(20), nullable=False),
        sa.Column("entry_price", PRICE, nullable=False),
        sa.Column("exit_price", PRICE, nullable=False),
        sa.Column("quantity", QUANTITY, nullable=False),
        sa.Column("gross_pnl", PRICE, nullable=False),
        sa.Column("fees", PRICE, nullable=False),
        sa.Column("slippage", PRICE, nullable=False),
        sa.Column("net_pnl", PRICE, nullable=False),
        sa.Column("strategy_id", sa.String(64), nullable=True),
        sa.Column("signal_id", sa.String(64), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(50), nullable=False),
        sa.Column("market_conditions", sa.JSON(), nullable=False),
        sa.Column("risk_config", sa.JSON(), nullable=False),
        sa.Column("execution_details", sa.JSON(), nullable=False),
    )
    op.create_index("ix_backtest_trades_backtest_id", "backtest_trades", ["backtest_id"])

    op.create_table(
        "backtest_equity_points",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "backtest_id",
            sa.Uuid(),
            sa.ForeignKey("backtests.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("portfolio_value", PRICE, nullable=False),
    )
    op.create_index(
        "ix_backtest_equity_points_backtest_time", "backtest_equity_points", ["backtest_id", "time"]
    )

    op.create_table(
        "market_replay_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "demo_account_id",
            sa.Uuid(),
            sa.ForeignKey("demo_accounts.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("symbol", sa.String(50), nullable=False),
        sa.Column("interval", sa.String(10), nullable=False),
        sa.Column("exchange", sa.String(50), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("initial_capital", PRICE, nullable=False),
        sa.Column("speed", sa.String(10), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("cursor_index", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_market_replay_sessions_user_id", "market_replay_sessions", ["user_id"])

    op.create_table(
        "execution_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "account_id",
            sa.Uuid(),
            sa.ForeignKey("demo_accounts.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "backtest_id",
            sa.Uuid(),
            sa.ForeignKey("backtests.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(50), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_index("ix_execution_events_account_time", "execution_events", ["account_id", "time"])


def downgrade() -> None:
    op.drop_index("ix_execution_events_account_time", table_name="execution_events")
    op.drop_table("execution_events")
    op.drop_index("ix_market_replay_sessions_user_id", table_name="market_replay_sessions")
    op.drop_table("market_replay_sessions")
    op.drop_index("ix_backtest_equity_points_backtest_time", table_name="backtest_equity_points")
    op.drop_table("backtest_equity_points")
    op.drop_index("ix_backtest_trades_backtest_id", table_name="backtest_trades")
    op.drop_table("backtest_trades")
    op.drop_index("ix_backtests_user_id_created_at", table_name="backtests")
    op.drop_table("backtests")
    op.drop_index("ix_demo_portfolio_snapshots_account_time", table_name="demo_portfolio_snapshots")
    op.drop_table("demo_portfolio_snapshots")
    op.drop_index("ix_demo_trades_account_closed_at", table_name="demo_trades")
    op.drop_table("demo_trades")
    op.drop_table("demo_positions")
    op.drop_index("ix_demo_fills_order_id", table_name="demo_fills")
    op.drop_table("demo_fills")
    op.drop_index("ix_demo_orders_account_symbol_status", table_name="demo_orders")
    op.drop_table("demo_orders")
    op.drop_table("demo_wallets")
    op.drop_index("ix_demo_accounts_user_id", table_name="demo_accounts")
    op.drop_table("demo_accounts")
