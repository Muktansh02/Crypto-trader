"""Phase 8: forecasting layer schema (forecasts, forecast_evaluations).

Revision ID: 0003
Revises: 0002
Create Date: 2026-08-07
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "forecasts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("forecast_id", sa.String(36), nullable=False, unique=True),
        sa.Column("market", sa.String(50), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("horizon", sa.String(10), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("model_id", sa.String(100), nullable=False),
        sa.Column("model_version", sa.String(100), nullable=False),
        sa.Column("model_library_version", sa.String(50), nullable=False),
        sa.Column("feature_version", sa.String(20), nullable=False),
        sa.Column("input_data_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("inference_latency_ms", sa.Float(), nullable=True),
        sa.Column("last_observed_value", sa.Float(), nullable=True),
        sa.Column("expected_return_pct", sa.Float(), nullable=True),
        sa.Column("direction", sa.String(10), nullable=True),
        sa.Column("uncertainty_score", sa.Float(), nullable=True),
        sa.Column("steps", sa.JSON(), nullable=False),
        sa.Column("warnings", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_forecasts_market_generated_at", "forecasts", ["market", "generated_at"])
    op.create_index("ix_forecasts_model_id", "forecasts", ["model_id"])

    op.create_table(
        "forecast_evaluations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "forecast_id",
            sa.String(36),
            sa.ForeignKey("forecasts.forecast_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("target_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("predicted_value", sa.Float(), nullable=False),
        sa.Column("actual_value", sa.Float(), nullable=False),
        sa.Column("absolute_error", sa.Float(), nullable=False),
        sa.Column("direction_correct", sa.Boolean(), nullable=True),
        sa.Column("within_prediction_interval", sa.Boolean(), nullable=True),
    )
    op.create_index("ix_forecast_evaluations_forecast_id", "forecast_evaluations", ["forecast_id"])


def downgrade() -> None:
    op.drop_table("forecast_evaluations")
    op.drop_table("forecasts")
