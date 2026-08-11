"""Phase 12: Strategy Candidate human-approval workflow (strategy_candidates)
plus an indexed `experiments.strategy_id` column for the Readiness Engine /
forward-test-evidence bridge to look up experiments by strategy without a
cross-DB-backend JSON path query.

Revision ID: 0006
Revises: 0005
Create Date: 2026-08-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("experiments", sa.Column("strategy_id", sa.String(100), nullable=True))
    op.create_index("ix_experiments_strategy_id", "experiments", ["strategy_id"])

    op.create_table(
        "strategy_candidates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "experiment_id",
            sa.Uuid(),
            sa.ForeignKey("experiments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("config_snapshot", sa.JSON(), nullable=False),
        sa.Column("evidence_summary", sa.JSON(), nullable=False),
        sa.Column(
            "reviewed_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_strategy_candidates_experiment_id", "strategy_candidates", ["experiment_id"]
    )
    op.create_index(
        "ix_strategy_candidates_user_status", "strategy_candidates", ["user_id", "status"]
    )


def downgrade() -> None:
    op.drop_table("strategy_candidates")
    op.drop_index("ix_experiments_strategy_id", table_name="experiments")
    op.drop_column("experiments", "strategy_id")
