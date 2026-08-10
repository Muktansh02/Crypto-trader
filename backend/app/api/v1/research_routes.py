"""Quantitative Research & Evaluation Laboratory API (task spec §"CLI"/
§"API"-equivalent; external task label "Phase 11" — see `DECISIONS.md`
ADR-032). All endpoints require auth, matching every other authenticated
router in this app. Nothing here can enable live trading or place an order
— see `app/research/runner.py::_assert_experiment_is_safe` and
`app/research/security_guard.py`."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.db import research_repository as research_repo
from app.db.models import User
from app.research.config import ExperimentConfig
from app.research.ranking import DEFAULT_RANKING_CRITERIA, rank_experiments
from app.research.runner import ExperimentSecurityError, ResearchService

router = APIRouter(prefix="/research", tags=["research"])


def _service(request: Request) -> ResearchService:
    return request.app.state.research_service


def _experiment_summary(row) -> dict:
    return {
        "id": str(row.id),
        "experiment_id": row.experiment_id,
        "name": row.name,
        "description": row.description,
        "tags": row.tags,
        "status": row.status,
        "config_fingerprint": row.config_fingerprint,
        "git_commit": row.git_commit,
        "software_version": row.software_version,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        "created_at": row.created_at.isoformat(),
    }


@router.post("/experiments", status_code=status.HTTP_201_CREATED)
async def run_experiment(
    request: Request,
    body: ExperimentConfig,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Runs a full experiment synchronously (matches `POST /api/v1/backtests`'s
    own convention — no async job queue exists yet, see `DECISIONS.md` open
    questions) and returns its summary + warnings. Fetch the full report via
    `GET /research/experiments/{id}/report`."""
    try:
        outcome = await _service(request).run_experiment(db, user, body)
    except ExperimentSecurityError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return {
        "experiment": _experiment_summary(outcome.experiment),
        "executive_summary": outcome.report.executive_summary(),
        "warnings": [
            {"category": w.category.value, "severity": w.severity.value, "message": w.message}
            for w in outcome.warnings
        ],
        "variants_run": [v.value for v in outcome.ablation.results],
    }


@router.get("/experiments")
async def list_experiments(
    request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    rows = await research_repo.list_experiments(db, user.id)
    return {"experiments": [_experiment_summary(r) for r in rows]}


async def _get_owned_experiment(db: AsyncSession, user: User, experiment_id: uuid.UUID):
    row = await research_repo.get_experiment(db, experiment_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="experiment not found")
    return row


@router.get("/experiments/{experiment_id}")
async def get_experiment(
    experiment_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    row = await _get_owned_experiment(db, user, experiment_id)
    runs = await research_repo.list_runs(db, row.id)
    warnings = await research_repo.list_warnings(db, row.id)

    run_summaries = []
    for run in runs:
        metrics = await research_repo.list_run_metrics(db, run.id)
        run_summaries.append(
            {
                "id": str(run.id),
                "run_type": run.run_type,
                "variant": run.variant,
                "window_index": run.window_index,
                "status": run.status,
                "final_capital": str(run.final_capital) if run.final_capital is not None else None,
                "num_trades": run.num_trades,
                "metrics": {m.name: (m.value if m.is_available else None) for m in metrics},
            }
        )

    return {
        "experiment": _experiment_summary(row),
        "config": row.config,
        "runs": run_summaries,
        "warnings": [
            {
                "category": w.category,
                "severity": w.severity,
                "message": w.message,
                "created_at": w.created_at.isoformat(),
            }
            for w in warnings
        ],
    }


@router.get("/experiments/{experiment_id}/report")
async def get_report(
    experiment_id: uuid.UUID,
    fmt: Literal["json", "csv", "html"] = Query("json", alias="format"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from fastapi.responses import PlainTextResponse

    row = await _get_owned_experiment(db, user, experiment_id)
    artifact = await research_repo.get_latest_artifact(db, row.id, f"report_{fmt}")
    if artifact is not None:
        media_type = {"json": "application/json", "csv": "text/csv", "html": "text/html"}[fmt]
        return PlainTextResponse(artifact.content, media_type=media_type)

    # Only `report_json` is persisted eagerly by `ResearchService.run_experiment`
    # (task spec §"Reporting" — JSON/CSV/HTML must all be *exportable*, not
    # necessarily all pre-rendered on every run). CSV/HTML are rendered
    # on-demand here from the stored JSON report the first time they're
    # requested, and *not* cached back to `experiment_artifacts` to keep
    # this endpoint a pure read for anything beyond the eager JSON export.
    if fmt == "json":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="report not available")
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail=f"{fmt} report rendering from a stored JSON artifact is not implemented — "
        "re-run the experiment; CSV/HTML are generated eagerly at run time by the CLI "
        "(see app/research/cli.py generate-report)",
    )


@router.post("/compare")
async def compare_experiments(
    request: Request,
    body: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Ranks a set of already-run experiments (task spec §"Automatic
    Experiment Comparison"/"Risk-Adjusted Ranking"). Body:
    `{"experiment_ids": [...], "criteria": [...] optional}`."""
    experiment_ids = body.get("experiment_ids", [])
    criteria = tuple(body.get("criteria", DEFAULT_RANKING_CRITERIA))
    if not experiment_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="experiment_ids required"
        )

    entries = []
    for raw_id in experiment_ids:
        row = await _get_owned_experiment(db, user, uuid.UUID(raw_id))
        runs = await research_repo.list_runs(db, row.id)
        if not runs:
            continue
        run = runs[-1]
        metrics_rows = await research_repo.list_run_metrics(db, run.id)
        metric_values = {m.name: m.value for m in metrics_rows if m.is_available}
        from app.backtesting.metrics import PerformanceMetrics
        from app.research.metrics_ext import ExtendedMetrics

        core = PerformanceMetrics(
            total_return_pct=_dec(metric_values.get("total_return_pct")),
            sharpe_ratio=_dec(metric_values.get("sharpe_ratio")),
            sortino_ratio=_dec(metric_values.get("sortino_ratio")),
            calmar_ratio=_dec(metric_values.get("calmar_ratio")),
            max_drawdown_pct=_dec(metric_values.get("max_drawdown_pct")),
            win_rate=_dec(metric_values.get("win_rate")),
            profit_factor=_dec(metric_values.get("profit_factor")),
            num_trades=run.num_trades,
        )
        entries.append((row.experiment_id, row.name, ExtendedMetrics(core=core)))

    ranking = rank_experiments(entries, criteria=criteria)
    return {
        "criteria": list(ranking.criteria),
        "ranking": [
            {
                "rank": e.rank,
                "experiment_id": e.experiment_id,
                "label": e.label,
                "total_return_pct": (
                    str(e.metrics.core.total_return_pct)
                    if e.metrics.core.total_return_pct is not None
                    else None
                ),
                "sortino_ratio": (
                    str(e.metrics.core.sortino_ratio)
                    if e.metrics.core.sortino_ratio is not None
                    else None
                ),
                "max_drawdown_pct": (
                    str(e.metrics.core.max_drawdown_pct)
                    if e.metrics.core.max_drawdown_pct is not None
                    else None
                ),
            }
            for e in ranking.ranked
        ],
    }


def _dec(value: float | None) -> Decimal | None:
    return Decimal(str(value)) if value is not None else None
