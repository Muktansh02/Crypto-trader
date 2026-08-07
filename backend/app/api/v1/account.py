"""Read-only account info/balance endpoints. No money-moving operations."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.api.v1.exchange import _map_exchange_error
from app.db.models import User
from app.domain.errors import ExchangeError

router = APIRouter(prefix="/account", tags=["account"])


@router.get("/info")
async def account_info(
    request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    service = request.app.state.account_sync_service
    try:
        account, _balances = await service.get_account_data(db, user)
    except ExchangeError as exc:
        raise _map_exchange_error(exc) from exc
    return account.model_dump(mode="json")


@router.get("/balances")
async def account_balances(
    request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    service = request.app.state.account_sync_service
    try:
        _account, balances = await service.get_account_data(db, user)
    except ExchangeError as exc:
        raise _map_exchange_error(exc) from exc
    return {"balances": [b.model_dump(mode="json") for b in balances]}
