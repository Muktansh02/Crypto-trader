"""Phase 11: Forward Testing / Paper Trading schema (forward_test_sessions,
forward_test_decisions, forward_test_metrics_snapshots,
forward_test_reconciliation_runs, forward_test_market_data_events,
forward_test_alerts, readiness_evidence).

Revision ID: 0004
Revises: 0003
Create Date: 2026-08-10
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

_PRICE = sa.Numeric(38, 18)


def upgrade() -> None:
    op.create_table(
        "forward_test_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "demo_account_id",
            sa.Uuid(),
            sa.ForeignKey("demo_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("strategy_ids", sa.JSON(), nullable=False),
        sa.Column("strategy_version", sa.String(50), nullable=False),
        sa.Column("markets", sa.JSON(), nullable=False),
        sa.Column("timeframes", sa.JSON(), nullable=False),
        sa.Column("use_forecast", sa.Boolean(), nullable=False),
        sa.Column("forecast_model_id", sa.String(100), nullable=True),
        sa.Column("forecast_version", sa.String(50), nullable=True),
        sa.Column("use_ai_advisory", sa.Boolean(), nullable=False),
        sa.Column("llm_model", sa.String(100), nullable=True),
        sa.Column("llm_prompt_version", sa.String(50), nullable=True),
        sa.Column("risk_configuration_version", sa.Integer(), nullable=False),
        sa.Column("risk_configuration_snapshot", sa.JSON(), nullable=False),
        sa.Column("starting_capital", _PRICE, nullable=False),
        sa.Column("config_snapshot", sa.JSON(), nullable=False),
        sa.Column("git_commit", sa.String(64), nullable=True),
        sa.Column(
            "baseline_backtest_id",
            sa.Uuid(),
            sa.ForeignKey("backtests.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("drift_state", sa.String(20), nullable=False),
        sa.Column("reconciliation_state", sa.String(20), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("stop_reason", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_forward_test_sessions_user_status", "forward_test_sessions", ["user_id", "status"]
    )

    op.create_table(
        "forward_test_decisions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey("forward_test_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("decision_id", sa.String(36), nullable=False),
        sa.Column("market", sa.String(50), nullable=False),
        sa.Column("timeframe", sa.String(10), nullable=True),
        sa.Column("strategy_id", sa.String(64), nullable=False),
        sa.Column("strategy_version", sa.String(50), nullable=False),
        sa.Column("outcome", sa.String(30), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("regime", sa.String(30), nullable=True),
        sa.Column("forecast_direction", sa.String(10), nullable=True),
        sa.Column("forecast_confidence", sa.Float(), nullable=True),
        sa.Column("forecast_model_version", sa.String(100), nullable=True),
        sa.Column("llm_stance", sa.String(20), nullable=True),
        sa.Column("llm_model", sa.String(100), nullable=True),
        sa.Column("risk_status", sa.String(20), nullable=True),
        sa.Column("order_id", sa.String(64), nullable=True),
        sa.Column("market_observation_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("order_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("fill_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("execution_latency_ms", sa.Float(), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_ft_decisions_session_time", "forward_test_decisions", ["session_id", "decision_at"]
    )
    op.create_index(
        "ix_ft_decisions_session_outcome", "forward_test_decisions", ["session_id", "outcome"]
    )

    op.create_table(
        "forward_test_metrics_snapshots",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey("forward_test_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window", sa.String(20), nullable=False),
        sa.Column("scope_type", sa.String(20), nullable=False),
        sa.Column("scope_value", sa.String(64), nullable=True),
        sa.Column("sample_size", sa.Integer(), nullable=False),
        sa.Column("insufficient_sample", sa.Boolean(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
    )
    op.create_index(
        "ix_ft_metrics_session_window_scope",
        "forward_test_metrics_snapshots",
        ["session_id", "window", "scope_type", "scope_value"],
    )

    op.create_table(
        "forward_test_reconciliation_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey("forward_test_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("mismatches", sa.JSON(), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False),
    )
    op.create_index(
        "ix_ft_reconciliation_session_time",
        "forward_test_reconciliation_runs",
        ["session_id", "run_at"],
    )

    op.create_table(
        "forward_test_market_data_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey("forward_test_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_type", sa.String(30), nullable=False),
        sa.Column("symbol", sa.String(50), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=False),
    )
    op.create_index(
        "ix_ft_market_data_events_session_time",
        "forward_test_market_data_events",
        ["session_id", "time"],
    )

    op.create_table(
        "forward_test_alerts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey("forward_test_sessions.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("alert_type", sa.String(50), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_ft_alerts_session_time", "forward_test_alerts", ["session_id", "created_at"]
    )

    op.create_table(
        "readiness_evidence",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("subject_type", sa.String(30), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("gate_id", sa.String(50), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("source", sa.String(100), nullable=False),
        sa.Column("source_id", sa.String(100), nullable=False),
        sa.Column("configuration_version", sa.String(50), nullable=True),
        sa.Column("calculation_method", sa.Text(), nullable=False),
        sa.Column("detail", sa.JSON(), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_readiness_evidence_subject",
        "readiness_evidence",
        ["subject_type", "subject_id", "gate_id"],
    )


def downgrade() -> None:
    op.drop_table("readiness_evidence")
    op.drop_table("forward_test_alerts")
    op.drop_table("forward_test_market_data_events")
    op.drop_table("forward_test_reconciliation_runs")
    op.drop_table("forward_test_metrics_snapshots")
    op.drop_table("forward_test_decisions")
    op.drop_table("forward_test_sessions")
