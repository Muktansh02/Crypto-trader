"""create initial time partitions for candles and order_book_snapshots

`candles` and `order_book_snapshots` are declared RANGE-partitioned on
`time` (see app/db/models/market_data.py) but PostgreSQL requires at least
one concrete partition before any row can be inserted into a partitioned
table. This migration creates monthly partitions covering a rolling window
(3 months back, 12 months forward from the migration date) plus a DEFAULT
partition as a safety net for any row that lands outside that window, so
inserts never fail outright while an operational job (Phase 3) has not yet
provisioned the next month's partition.

Operational note: provisioning future partitions on an ongoing basis is a
Phase 3 (Market Data & Storage) job, not a one-time migration concern —
this migration only guarantees the schema is immediately usable.

Revision ID: 4ded01b6751b
Revises: bc1efa8d5335
Create Date: 2026-08-07 05:25:20.396665

"""

from collections.abc import Sequence
from datetime import date

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4ded01b6751b"
down_revision: str | Sequence[str] | None = "bc1efa8d5335"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PARTITIONED_TABLES = ("candles", "order_book_snapshots")
MONTHS_BACK = 3
MONTHS_FORWARD = 12


def _add_months(anchor: date, months: int) -> date:
    total = (anchor.year * 12 + (anchor.month - 1)) + months
    year, month = divmod(total, 12)
    return date(year, month + 1, 1)


def _month_bounds(anchor: date, offset: int) -> tuple[date, date]:
    start = _add_months(date(anchor.year, anchor.month, 1), offset)
    end = _add_months(start, 1)
    return start, end


def upgrade() -> None:
    anchor = date.today()
    for table in PARTITIONED_TABLES:
        op.execute(f"CREATE TABLE {table}_default PARTITION OF {table} DEFAULT")
        for offset in range(-MONTHS_BACK, MONTHS_FORWARD + 1):
            start, end = _month_bounds(anchor, offset)
            partition_name = f"{table}_{start.strftime('%Y_%m')}"
            op.execute(
                f"CREATE TABLE {partition_name} PARTITION OF {table} "
                f"FOR VALUES FROM ('{start.isoformat()}') TO ('{end.isoformat()}')"
            )


def downgrade() -> None:
    anchor = date.today()
    for table in PARTITIONED_TABLES:
        for offset in range(-MONTHS_BACK, MONTHS_FORWARD + 1):
            start, _ = _month_bounds(anchor, offset)
            partition_name = f"{table}_{start.strftime('%Y_%m')}"
            op.execute(f"DROP TABLE IF EXISTS {partition_name}")
        op.execute(f"DROP TABLE IF EXISTS {table}_default")
