"""Health endpoints — liveness and readiness (DEPLOYMENT.md §7)."""

from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.redis import get_redis_client
from app.core.responses import APIResponse
from app.db.session import get_db_session

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/health", tags=["health"])


@router.get("", summary="Liveness probe")
async def health(
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[dict[str, Any]]:
    return APIResponse(
        data={"status": "ok", "service": settings.APP_NAME, "version": settings.APP_VERSION}
    )


@router.get("/ready", summary="Readiness probe")
async def readiness(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> APIResponse[dict[str, Any]]:
    checks: dict[str, str] = {}

    try:
        await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:  # noqa: BLE001
        logger.warning("readiness_check_failed", dependency="database")
        checks["database"] = "unavailable"

    try:
        redis_client = get_redis_client(settings)
        await redis_client.ping()
        checks["redis"] = "ok"
    except Exception:  # noqa: BLE001
        logger.warning("readiness_check_failed", dependency="redis")
        checks["redis"] = "unavailable"

    overall = "ok" if all(v == "ok" for v in checks.values()) else "degraded"
    return APIResponse(data={"status": overall, "checks": checks})
