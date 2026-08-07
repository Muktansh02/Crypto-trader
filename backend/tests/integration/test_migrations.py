"""Migration tests — the `_apply_migrations` session fixture in conftest.py
already proves `alembic upgrade head` succeeds against a real database
(every test in this suite depends on it transitively); these tests assert
what that migration actually produced.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration

EXPECTED_TABLES = {
    "users", "roles", "user_roles", "dashboard_preferences",
    "exchange_accounts", "api_credentials", "wallets",
    "portfolios", "portfolio_assets", "coins", "markets",
    "candles", "order_book_snapshots", "orders", "trades", "positions",
    "strategies", "strategy_parameters", "risk_profiles", "risk_rules",
    "forecast_results", "ai_analyses", "notifications",
    "trading_sessions", "execution_logs", "audit_logs",
    "system_settings", "feature_flags", "performance_metrics", "test_runs",
    "trade_journal_entries", "watchlists", "watchlist_items",
    "favorites", "market_alerts",
}  # fmt: skip


async def test_all_35_domain_tables_exist(db_session: AsyncSession) -> None:
    result = await db_session.execute(
        text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
            "AND tablename !~ '_(20[0-9]{2}_[0-9]{2}|default)$'"
        )
    )
    tables = {row[0] for row in result} - {"alembic_version"}
    assert tables == EXPECTED_TABLES
    assert len(EXPECTED_TABLES) == 35


async def test_default_roles_are_seeded(db_session: AsyncSession) -> None:
    result = await db_session.execute(text("SELECT name FROM roles ORDER BY name"))
    assert [row[0] for row in result] == ["admin", "trader", "viewer"]


async def test_candles_table_is_partitioned_with_default_catchall(db_session: AsyncSession) -> None:
    result = await db_session.execute(
        text("SELECT relkind::text FROM pg_class WHERE relname = 'candles'")
    )
    assert result.scalar_one() == "p"  # 'p' = partitioned table

    result = await db_session.execute(
        text(
            "SELECT inhrelid::regclass::text FROM pg_inherits WHERE inhparent = 'candles'::regclass"
        )
    )
    partitions = {row[0] for row in result}
    assert "candles_default" in partitions
    assert len(partitions) > 1


async def test_order_book_snapshots_table_is_partitioned(db_session: AsyncSession) -> None:
    result = await db_session.execute(
        text("SELECT relkind::text FROM pg_class WHERE relname = 'order_book_snapshots'")
    )
    assert result.scalar_one() == "p"


async def test_native_enum_types_use_lowercase_values(db_session: AsyncSession) -> None:
    """Regression test for the bug caught during Phase 2 build: SQLAlchemy's
    default `Enum` stores Python member *names* (`'DEMO'`), not `.value`
    (`'demo'`) — `Base.type_annotation_map` in app/db/models/base.py fixes
    this. If it regresses, this enum's labels silently go back to uppercase.
    """
    result = await db_session.execute(
        text(
            "SELECT e.enumlabel FROM pg_enum e "
            "JOIN pg_type t ON e.enumtypid = t.oid "
            "WHERE t.typname = 'trading_mode' ORDER BY e.enumsortorder"
        )
    )
    assert [row[0] for row in result] == ["demo", "forward_test", "live"]


async def test_gen_random_uuid_default_works(db_session: AsyncSession) -> None:
    result = await db_session.execute(
        text(
            "INSERT INTO coins (symbol, name) VALUES ('MIGTEST', 'Migration Test Coin') RETURNING id"
        )
    )
    row_id = result.scalar_one()
    assert row_id is not None
