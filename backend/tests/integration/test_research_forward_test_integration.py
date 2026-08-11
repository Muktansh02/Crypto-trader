"""Phase 12 "Readiness Integration" / "Forward Test Integration" (task
spec): the Research Lab must provide evidence to the Readiness Engine, and
`drift.py` must prefer real completed `ForwardTestSession` evidence over the
walk-forward proxy when it exists — using the same real app/DB fixtures
`test_forward_testing.py` already established."""

from __future__ import annotations

import json
import uuid

import pytest

from app.db import forward_test_repository as ft_repo
from app.db import research_repository as research_repo
from app.readiness.engine import ReadinessEngine
from app.readiness.models import GateStatus
from app.research.config import config_fingerprint
from app.research.drift import pull_real_forward_metrics
from tests.integration.test_forward_testing import _build_started_runner, _default_config


def _minimal_experiment_config_dict(strategy_id: str) -> dict:
    import datetime as dt

    from app.research.config import ExperimentConfig, StrategySpec

    config = ExperimentConfig(
        experiment_id=f"exp-bridge-{uuid.uuid4().hex[:8]}",
        name="bridge test",
        market_universe=("BTC-USDT",),
        timeframe="1h",
        start=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
        end=dt.datetime(2025, 2, 1, tzinfo=dt.UTC),
        strategy=StrategySpec(strategy_id=strategy_id),
    )
    return json.loads(config.model_dump_json()), config


@pytest.mark.asyncio
async def test_readiness_research_gate_passes_with_completed_experiment(demo_client):
    app, user, row, runner = await _build_started_runner(demo_client)
    strategy_id = "trend-following"  # matches _default_config's strategy_ids

    async with app.state.session_factory() as session:
        config_dict, config = _minimal_experiment_config_dict(strategy_id)
        experiment = await research_repo.create_experiment(
            session,
            user_id=user.id,
            experiment_id=config.experiment_id,
            name=config.name,
            description="",
            tags=[],
            config=config_dict,
            config_fingerprint=config_fingerprint(config),
            dataset_version_id=None,
            git_commit=None,
            software_version=config.software_version,
            strategy_id=strategy_id,
        )
        await session.flush()
        await research_repo.finalize_experiment(session, experiment, status="COMPLETED")
        await session.commit()

        results = await ReadinessEngine().evaluate(session, session_id=row.id)

    by_gate = {r.gate_id: r for r in results}
    assert "research_validation" in by_gate
    assert by_gate["research_validation"].status is GateStatus.PASS
    assert by_gate["research_validation"].detail["backing_experiment_count"] == 1


@pytest.mark.asyncio
async def test_readiness_research_gate_fails_on_critical_warning(demo_client):
    app, user, row, runner = await _build_started_runner(demo_client)
    strategy_id = "trend-following"

    async with app.state.session_factory() as session:
        config_dict, config = _minimal_experiment_config_dict(strategy_id)
        experiment = await research_repo.create_experiment(
            session,
            user_id=user.id,
            experiment_id=config.experiment_id,
            name=config.name,
            description="",
            tags=[],
            config=config_dict,
            config_fingerprint=config_fingerprint(config),
            dataset_version_id=None,
            git_commit=None,
            software_version=config.software_version,
            strategy_id=strategy_id,
        )
        await session.flush()
        await research_repo.finalize_experiment(session, experiment, status="COMPLETED")

        from app.research.warnings_engine import ResearchWarning, WarningCategory, WarningSeverity

        await research_repo.record_warnings(
            session,
            experiment.id,
            None,
            [
                ResearchWarning(
                    WarningCategory.OVERFITTING,
                    WarningSeverity.CRITICAL,
                    "synthetic overfitting warning for test",
                )
            ],
        )
        await session.commit()

        results = await ReadinessEngine().evaluate(session, session_id=row.id)

    by_gate = {r.gate_id: r for r in results}
    assert by_gate["research_validation"].status is GateStatus.FAIL


@pytest.mark.asyncio
async def test_readiness_research_gate_insufficient_evidence_with_no_experiment(demo_client):
    app, user, row, runner = await _build_started_runner(demo_client)

    async with app.state.session_factory() as session:
        results = await ReadinessEngine().evaluate(session, session_id=row.id)

    by_gate = {r.gate_id: r for r in results}
    assert by_gate["research_validation"].status is GateStatus.INSUFFICIENT_EVIDENCE


@pytest.mark.asyncio
async def test_pull_real_forward_metrics_returns_none_without_a_completed_session(demo_client):
    app, user, row, runner = await _build_started_runner(demo_client)

    async with app.state.session_factory() as session:
        return_pct, session_id = await pull_real_forward_metrics(
            session, strategy_id="trend-following"
        )
    assert return_pct is None
    assert session_id is None


@pytest.mark.asyncio
async def test_pull_real_forward_metrics_prefers_real_completed_session_evidence(demo_client):
    app, user, row, runner = await _build_started_runner(
        demo_client, config=_default_config(name="completed forward session")
    )

    async with app.state.session_factory() as session:
        attached_row = await ft_repo.get_session(session, row.id)
        await ft_repo.update_session_status(session, attached_row, status="RUNNING")
        await ft_repo.update_session_status(session, attached_row, status="COMPLETED")
        await ft_repo.save_metrics_snapshot(
            session,
            session_id=row.id,
            window="all",
            scope_type="session",
            scope_value=None,
            sample_size=25,
            insufficient_sample=False,
            metrics={"total_return_pct": 12.5},
        )
        await session.commit()

        return_pct, forward_session_id = await pull_real_forward_metrics(
            session, strategy_id="trend-following"
        )

    assert return_pct == 12.5 or float(return_pct) == 12.5
    assert forward_session_id == row.id

    from decimal import Decimal

    from app.backtesting.metrics import PerformanceMetrics
    from app.research.drift import compare_backtest_to_forward
    from app.research.metrics_ext import ExtendedMetrics

    drift = compare_backtest_to_forward(
        ExtendedMetrics(core=PerformanceMetrics(total_return_pct=Decimal("13.0"))),
        None,
        real_forward_return_pct=Decimal(str(return_pct)),
        forward_test_session_id=forward_session_id,
    )
    assert drift.is_proxy is False
    assert drift.forward_test_session_id == row.id
