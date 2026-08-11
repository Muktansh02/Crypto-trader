"""Phase 12 (production infra/reliability): system_heartbeats, alert_events.

Revision ID: 0007
Revises: 0006
Create Date: 2026-08-08

Originally numbered 0004 on its own branch (`claude/phase-12-production-
deployment-dk5szx`) with down_revision "0003" — renumbered during the
six-branch consolidation merge (`DECISIONS.md` ADR-040) to chain after
0004 (forward testing)/0005 (research lab)/0006 (strategy candidates),
which were merged from a different branch and already claimed "0004".
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "system_heartbeats",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bot_id", sa.String(100), nullable=False),
        sa.Column("process_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.String(50), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("last_processed_event", sa.String(200), nullable=True),
        sa.Column("details", sa.JSON(), nullable=False, server_default="{}"),
    )
    op.create_index(
        "ix_system_heartbeats_bot_id_recorded_at",
        "system_heartbeats",
        ["bot_id", "recorded_at"],
    )

    op.create_table(
        "alert_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("code", sa.String(100), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("context", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("delivered_webhook", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_alert_events_created_at", "alert_events", ["created_at"])


def downgrade() -> None:
    op.drop_table("alert_events")
    op.drop_table("system_heartbeats")
