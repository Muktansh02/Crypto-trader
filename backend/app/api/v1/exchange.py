"""Exchange connection endpoints — read-only account connectivity only.

No endpoint here (or anywhere in this router prefix) can place, cancel, or
modify an order, or move funds. See app/exchanges/base.py.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.db.models import User
from app.domain.errors import ExchangeError

router = APIRouter(prefix="/exchange", tags=["exchange"])


class ConnectRequest(BaseModel):
    api_key: str = Field(min_length=1)
    api_secret: str = Field(min_length=1)


class ConnectResponse(BaseModel):
    connected: bool
    masked_api_key: str


def _map_exchange_error(exc: ExchangeError) -> HTTPException:
    from app.domain.errors import AuthenticationError, RateLimitError

    if isinstance(exc, AuthenticationError):
        code = status.HTTP_401_UNAUTHORIZED
    elif isinstance(exc, RateLimitError):
        code = status.HTTP_429_TOO_MANY_REQUESTS
    else:
        code = status.HTTP_502_BAD_GATEWAY
    return HTTPException(status_code=code, detail=exc.to_public_dict())


@router.post("/connect", response_model=ConnectResponse)
async def connect(
    request: Request,
    body: ConnectRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConnectResponse:
    service = request.app.state.account_sync_service
    try:
        result = await service.connect(db, user, body.api_key, body.api_secret)
    except ExchangeError as exc:
        raise _map_exchange_error(exc) from exc
    return ConnectResponse(connected=True, masked_api_key=result.masked_api_key)


@router.delete("/disconnect")
async def disconnect(
    request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    service = request.app.state.account_sync_service
    disconnected = await service.disconnect(db, user)
    return {"disconnected": disconnected}


@router.post("/verify")
async def verify(
    request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    service = request.app.state.account_sync_service
    try:
        ok = await service.verify(db, user)
    except ExchangeError as exc:
        raise _map_exchange_error(exc) from exc
    return {"verified": ok}


@router.get("/status")
async def status_endpoint(
    request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    service = request.app.state.account_sync_service
    connection_status = await service.get_connection_status(db, user)
    health = request.app.state.market_health.all()
    return {
        "connection": connection_status.model_dump(mode="json"),
        "market_data_health": [h.model_dump(mode="json") for h in health],
        "live_trading_enabled": request.app.state.settings.live_trading_enabled,
    }
