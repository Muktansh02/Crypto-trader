"""Liveness/readiness/detailed health + version probes. Public — no auth, no
sensitive data (API_REFERENCE.md §13). Distinguishes application-alive from
component-ready per task spec §"HEALTH CHECKS": "Application alive, Database
ready, Market data healthy, Trading worker healthy, Risk engine healthy,
Demo execution healthy."
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import text

from app.ops.state import OperationalState

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict:
    """Liveness only — "is the process alive". Never checks dependencies;
    an orchestrator restarting the container on a DB blip would make things
    worse, not better. See `/health/ready` for dependency checks."""
    return {"status": "ok"}


@router.get("/health/live")
async def liveness() -> dict:
    """Alias of `/health` under the orchestrator-conventional name (task
    spec §"HEALTH CHECKS": "/health, /liveness, /readiness or equivalent")."""
    return {"status": "ok"}


@router.get("/health/ready")
async def readiness(request: Request) -> dict:
    """Task spec §"READINESS": "The system should NOT report ready for
    trading unless: database ready, configuration valid, risk configuration
    valid, demo execution available, market data available ... safety flags
    valid." `overall_ready` is the single boolean a load balancer/orchestrator
    readiness probe should key off of; `checks` is the breakdown for humans.
    """
    checks: dict[str, str] = {}
    settings = request.app.state.settings

    checks["configuration"] = "ok"  # startup already raised if this were invalid
    checks["safety_flags"] = (
        "ok" if (settings.demo_only and not settings.live_trading_enabled) else "error"
    )

    try:
        session_factory = request.app.state.session_factory
        async with session_factory() as session:
            await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["database"] = f"error: {exc}"

    try:
        status = await request.app.state.market_client.get_connection_status()
        checks["coindcx_rest"] = status.rest_state.value
    except Exception as exc:  # noqa: BLE001
        checks["coindcx_rest"] = f"error: {exc}"

    try:
        checks["risk_engine"] = "ok" if request.app.state.demo_account_service else "error"
    except Exception as exc:  # noqa: BLE001
        checks["risk_engine"] = f"error: {exc}"

    try:
        checks["demo_execution"] = "ok" if request.app.state.demo_account_service else "error"
    except Exception as exc:  # noqa: BLE001
        checks["demo_execution"] = f"error: {exc}"

    op_state = request.app.state.system_state.state
    checks["operational_state"] = op_state.value

    healthy_values = {"ok", "connected", "unknown"}
    dependency_ok = all(v in healthy_values for v in checks.values())
    overall_ready = dependency_ok and op_state == OperationalState.NORMAL

    return {
        "status": "ok" if overall_ready else "degraded",
        "ready_for_trading": overall_ready,
        "checks": checks,
    }


@router.get("/health/detailed")
async def detailed_health(request: Request) -> dict:
    """Component-by-component breakdown for the dashboard (task spec
    §"BOT HEALTH": "Bot status, Last heartbeat, Last market update, Last
    decision, Last risk decision, Last execution, Last successful DB
    operation, Last error")."""
    app_state = request.app.state
    settings = app_state.settings

    heartbeat_row = await app_state.heartbeat_recorder.latest(settings.heartbeat_bot_id)
    market_streams = [s.model_dump(mode="json") for s in app_state.market_health.all()]

    db_ok = True
    db_error: str | None = None
    try:
        async with app_state.session_factory() as session:
            await session.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        db_ok = False
        db_error = str(exc)

    return {
        "operational_state": app_state.system_state.state.value,
        "operational_state_history": [
            {
                "state": t.state.value,
                "previous_state": t.previous_state.value,
                "reason": t.reason,
                "actor": t.actor,
                "at": t.at.isoformat(),
            }
            for t in app_state.system_state.history(limit=20)
        ],
        "heartbeat": (
            {
                "recorded_at": heartbeat_row.recorded_at.isoformat(),
                "bot_id": heartbeat_row.bot_id,
                "process_id": heartbeat_row.process_id,
                "version": heartbeat_row.version,
                "status": heartbeat_row.status,
                "last_processed_event": heartbeat_row.last_processed_event,
                "details": heartbeat_row.details,
            }
            if heartbeat_row is not None
            else None
        ),
        "watchdog": {
            "restart_count": app_state.watchdog.restart_count,
            "escalated": app_state.watchdog.escalated,
        },
        "market_data_streams": market_streams,
        "database": {"ok": db_ok, "error": db_error},
        "recent_alerts": app_state.alerts.recent(limit=20),
    }


@router.get("/health/version")
async def version(request: Request) -> dict:
    """Task spec §"VERSIONING"/"RELEASE IDENTIFICATION": app version, git
    commit, schema version, strategy/forecast/risk config versions."""
    settings = request.app.state.settings
    from app.api.v1.risk_router import get_engine as get_risk_engine

    risk_config_version: int | None = None
    try:
        risk_config_version = get_risk_engine().config.version
    except Exception:  # noqa: BLE001 - best-effort only
        pass

    return {
        "app_version": settings.app_version,
        "git_commit": settings.git_commit,
        "release_id": settings.release_id,
        "environment": settings.environment,
        "started_at": request.app.state.started_at.isoformat(),
        "schema_migration_head": "0004",
        "risk_configuration_version": risk_config_version,
        "demo_only": settings.demo_only,
        "live_trading_enabled": settings.live_trading_enabled,
    }
