"""Forward Testing / Paper Trading control + dashboard API. Every endpoint
is authenticated (`get_current_user`, same JWT dependency every other
authenticated endpoint uses — task spec "SECURITY": "All session control
endpoints must be authenticated.") and ownership-checked. Mounted at
`/api/v1/forward-testing` via `router.py`, mirroring
`orchestrator_routes.py`'s pattern.
"""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.db.models import ForwardTestSession, User
from app.forward_testing.factory import build_runner
from app.forward_testing.models import ForwardTestSessionConfig
from app.forward_testing.report import build_report_data, to_csv, to_html, to_json
from app.forward_testing.runner import ForwardTestRunner
from app.forward_testing.session_service import (
    SessionValidationError,
    config_from_row,
    create_session,
    get_owned_session,
    validate_start_preconditions,
)
from app.readiness.engine import ReadinessEngine
from app.strategies.market_types import Timeframe

router = APIRouter(prefix="/forward-testing", tags=["forward-testing"])


class CreateSessionIn(BaseModel):
    # Explicit, not just absent-and-ignored: a client sending "mode": "live"
    # must get a REJECTED 422, not have it silently ignored — task spec
    # "CRITICAL SAFETY TEST: Attempt to configure forward test as live ->
    # Expected: REJECTED".
    mode: Literal["demo"] = "demo"
    name: str = Field(min_length=1, max_length=200)
    demo_account_id: uuid.UUID | None = None
    starting_capital: float = Field(default=100_000.0, gt=0)
    markets: list[str] = Field(min_length=1)
    timeframes: list[Timeframe] = Field(default_factory=lambda: [Timeframe.H1])
    strategy_ids: list[str] = Field(min_length=1)
    use_forecast: bool = True
    forecast_model_id: str | None = None
    use_ai_advisory: bool = False
    llm_model: str | None = None
    risk_profile: str = "conservative"
    poll_interval_seconds: float = Field(default=30.0, ge=5.0, le=3600.0)
    position_monitor_interval_seconds: float = Field(default=15.0, ge=5.0, le=600.0)
    reconciliation_interval_seconds: float = Field(default=300.0, ge=30.0, le=3600.0)
    max_trades_per_day: int = Field(default=20, ge=0, le=1000)
    baseline_backtest_id: uuid.UUID | None = None


def _registry(request: Request) -> dict[str, ForwardTestRunner]:
    return request.app.state.forward_test_registry


def _session_summary(row: ForwardTestSession, runner: ForwardTestRunner | None) -> dict:
    return {
        "id": str(row.id),
        "name": row.name,
        "status": row.status,
        "demo_account_id": str(row.demo_account_id),
        "markets": row.markets,
        "timeframes": row.timeframes,
        "strategy_ids": row.strategy_ids,
        "starting_capital": str(row.starting_capital),
        "drift_state": row.drift_state,
        "reconciliation_state": row.reconciliation_state,
        "start_time": row.start_time.isoformat() if row.start_time else None,
        "end_time": row.end_time.isoformat() if row.end_time else None,
        "stop_reason": row.stop_reason,
        "baseline_backtest_id": str(row.baseline_backtest_id) if row.baseline_backtest_id else None,
        "health": runner.health.to_dict() if runner is not None else None,
    }


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def create_forward_test_session(
    body: CreateSessionIn,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    try:
        config = ForwardTestSessionConfig(
            mode=body.mode,
            name=body.name,
            demo_account_id=body.demo_account_id,
            starting_capital=body.starting_capital,
            markets=tuple(body.markets),
            timeframes=tuple(body.timeframes),
            strategy_ids=tuple(body.strategy_ids),
            use_forecast=body.use_forecast,
            forecast_model_id=body.forecast_model_id,
            use_ai_advisory=body.use_ai_advisory,
            llm_model=body.llm_model,
            risk_profile=body.risk_profile,  # type: ignore[arg-type]
            poll_interval_seconds=body.poll_interval_seconds,
            position_monitor_interval_seconds=body.position_monitor_interval_seconds,
            reconciliation_interval_seconds=body.reconciliation_interval_seconds,
            max_trades_per_day=body.max_trades_per_day,
            baseline_backtest_id=body.baseline_backtest_id,
            created_by=str(user.id),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        row = await create_session(
            session,
            user=user,
            config=config,
            demo_account_service=request.app.state.demo_account_service,
        )
    except SessionValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return _session_summary(row, None)


@router.get("/sessions")
async def list_forward_test_sessions(
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    status_filter: str | None = Query(default=None, alias="status"),
):
    from app.db import forward_test_repository as ft_repo

    rows = await ft_repo.list_sessions(session, user_id=user.id, status=status_filter)
    registry = _registry(request)
    return {"sessions": [_session_summary(row, registry.get(str(row.id))) for row in rows]}


async def _get_owned_row(
    session: AsyncSession, *, user: User, session_id: uuid.UUID
) -> ForwardTestSession:
    try:
        return await get_owned_session(session, user=user, session_id=session_id)
    except SessionValidationError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/sessions/{session_id}")
async def get_forward_test_session(
    session_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    row = await _get_owned_row(session, user=user, session_id=session_id)
    runner = _registry(request).get(str(session_id))
    return _session_summary(row, runner)


@router.post("/sessions/{session_id}/start")
async def start_forward_test_session(
    session_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    row = await _get_owned_row(session, user=user, session_id=session_id)
    if row.status != "CREATED":
        raise HTTPException(status_code=409, detail=f"cannot start from status {row.status}")

    config = config_from_row(row)

    try:
        await validate_start_preconditions(
            session,
            settings=request.app.state.settings,
            market_client=request.app.state.market_client,
            config=config,
        )
    except SessionValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    runner = build_runner(
        request.app,
        session_id=session_id,
        config=config,
        owner=user,
        demo_account_id=row.demo_account_id,
    )
    try:
        await runner.start()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _registry(request)[str(session_id)] = runner
    await session.refresh(row)
    return _session_summary(row, runner)


def _get_owned_runner(request: Request, *, session_id: uuid.UUID, user: User) -> ForwardTestRunner:
    runner = _registry(request).get(str(session_id))
    if runner is None:
        raise HTTPException(
            status_code=409, detail="session is not currently running in this process"
        )
    if runner.owner_id != user.id:
        raise HTTPException(status_code=404, detail="session not found")
    return runner


@router.post("/sessions/{session_id}/pause")
async def pause_forward_test_session(
    session_id: uuid.UUID, request: Request, user: User = Depends(get_current_user)
):
    runner = _get_owned_runner(request, session_id=session_id, user=user)
    try:
        await runner.pause()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": runner.status.value}


@router.post("/sessions/{session_id}/resume")
async def resume_forward_test_session(
    session_id: uuid.UUID, request: Request, user: User = Depends(get_current_user)
):
    runner = _get_owned_runner(request, session_id=session_id, user=user)
    try:
        await runner.resume()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": runner.status.value}


@router.post("/sessions/{session_id}/stop")
async def stop_forward_test_session(
    session_id: uuid.UUID, request: Request, user: User = Depends(get_current_user)
):
    runner = _get_owned_runner(request, session_id=session_id, user=user)
    await runner.stop(reason="stopped via API")
    return {"status": runner.status.value}


@router.get("/sessions/{session_id}/decisions")
async def list_session_decisions(
    session_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    limit: int = 100,
    outcome: str | None = None,
):
    from app.db import forward_test_repository as ft_repo

    await _get_owned_row(session, user=user, session_id=session_id)
    rows = await ft_repo.list_decisions(
        session, session_id=session_id, outcome=outcome, limit=min(limit, 1000)
    )
    return {
        "decisions": [
            {
                "decision_id": r.decision_id,
                "market": r.market,
                "timeframe": r.timeframe,
                "strategy_id": r.strategy_id,
                "outcome": r.outcome,
                "reason": r.reason,
                "regime": r.regime,
                "forecast_direction": r.forecast_direction,
                "llm_stance": r.llm_stance,
                "risk_status": r.risk_status,
                "order_id": r.order_id,
                "decision_at": r.decision_at.isoformat(),
                "execution_latency_ms": r.execution_latency_ms,
            }
            for r in rows
        ]
    }


@router.get("/sessions/{session_id}/metrics")
async def get_session_metrics(
    session_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    from app.db import forward_test_repository as ft_repo

    await _get_owned_row(session, user=user, session_id=session_id)
    snapshots = await ft_repo.latest_metrics_snapshots(session, session_id=session_id)
    return {
        "metrics": [
            {
                "window": s.window,
                "scope_type": s.scope_type,
                "scope_value": s.scope_value,
                "sample_size": s.sample_size,
                "insufficient_sample": s.insufficient_sample,
                "metrics": s.metrics,
                "computed_at": s.computed_at.isoformat(),
            }
            for s in snapshots
        ]
    }


@router.get("/sessions/{session_id}/reconciliation")
async def get_session_reconciliation(
    session_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    limit: int = 50,
):
    from app.db import forward_test_repository as ft_repo

    await _get_owned_row(session, user=user, session_id=session_id)
    rows = await ft_repo.list_reconciliation_runs(
        session, session_id=session_id, limit=min(limit, 500)
    )
    return {
        "runs": [
            {"status": r.status, "run_at": r.run_at.isoformat(), "mismatches": r.mismatches}
            for r in rows
        ]
    }


@router.get("/sessions/{session_id}/alerts")
async def get_session_alerts(
    session_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    limit: int = 100,
):
    from app.db import forward_test_repository as ft_repo

    await _get_owned_row(session, user=user, session_id=session_id)
    rows = await ft_repo.list_alerts(session, session_id=session_id, limit=min(limit, 500))
    return {
        "alerts": [
            {
                "severity": a.severity,
                "alert_type": a.alert_type,
                "message": a.message,
                "created_at": a.created_at.isoformat(),
            }
            for a in rows
        ]
    }


@router.get("/sessions/{session_id}/readiness")
async def get_session_readiness(
    session_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    await _get_owned_row(session, user=user, session_id=session_id)
    results = await ReadinessEngine().evaluate(session, session_id=session_id)
    return {
        "gates": [
            {
                "gate_id": r.gate_id,
                "status": r.status.value,
                "source": r.source,
                "source_id": r.source_id,
                "configuration_version": r.configuration_version,
                "calculation_method": r.calculation_method,
                "detail": r.detail,
                "evaluated_at": r.evaluated_at.isoformat(),
            }
            for r in results
        ]
    }


@router.get("/sessions/{session_id}/report")
async def get_session_report(
    session_id: uuid.UUID,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    report_format: str = Query(default="json", alias="format"),
):
    row = await _get_owned_row(session, user=user, session_id=session_id)
    data = await build_report_data(session, session_row=row)
    if report_format == "csv":
        return Response(content=to_csv(data), media_type="text/csv")
    if report_format == "html":
        return Response(content=to_html(data), media_type="text/html")
    return Response(content=to_json(data), media_type="application/json")
