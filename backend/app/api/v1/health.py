"""Liveness/readiness probes. Public — no auth, no sensitive data
(API_REFERENCE.md §13)."""

from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import text

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict:
    return {"status": "ok"}


@router.get("/health/ready")
async def readiness(request: Request) -> dict:
    checks: dict[str, str] = {}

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

    overall_ok = all(v == "ok" or v in ("connected", "unknown") for v in checks.values())
    return {"status": "ok" if overall_ok else "degraded", "checks": checks}
