"""Demo Trading API (task spec §"API", §"Frontend API Safety").

Every value returned here — balances, P&L, order status, fill price,
portfolio value — is computed server-side by `DemoAccountService` from the
ledger/position/order state in the database; nothing accepts a
client-supplied balance or price. No endpoint in this router (or anywhere in
this prefix) can place, cancel, or modify a *real* CoinDCX order — see
`app/execution/live_engine.py` and `tests/security/test_no_live_execution.py`.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.db.models import DemoAccount, User
from app.domain.trading import OrderSide, OrderType, TrailingStopConfig
from app.services.demo_account_service import (
    DemoAccountNotFoundError,
    DemoAccountService,
    DemoOrderNotFoundError,
    TradingHaltedError,
)

router = APIRouter(prefix="/demo", tags=["demo"])


def _service(request: Request) -> DemoAccountService:
    return request.app.state.demo_account_service


def _account_dict(account: DemoAccount) -> dict:
    return {
        "id": str(account.id),
        "name": account.name,
        "exchange_name": account.exchange_name,
        "base_currency": account.base_currency,
        "status": account.status,
        "initial_capital": str(account.initial_capital),
        "max_capital": str(account.max_capital) if account.max_capital is not None else None,
        "max_position_size_pct": str(account.max_position_size_pct),
        "max_open_positions": account.max_open_positions,
        "max_capital_deployed_pct": str(account.max_capital_deployed_pct),
        "maker_fee_bps": str(account.maker_fee_bps),
        "taker_fee_bps": str(account.taker_fee_bps),
        "slippage_model": account.slippage_model,
        "slippage_config": account.slippage_config,
        "latency_ms": account.latency_ms,
        "latency_jitter_ms": account.latency_jitter_ms,
        "created_at": account.created_at.isoformat(),
        "reset_at": account.reset_at.isoformat() if account.reset_at else None,
    }


class CreateDemoAccountRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    base_currency: str = Field(default="INR", min_length=1, max_length=20)
    initial_capital: Decimal = Field(gt=0)
    max_capital: Decimal | None = Field(default=None, gt=0)
    max_position_size_pct: Decimal = Field(default=Decimal("20"), gt=0, le=100)
    max_open_positions: int = Field(default=10, gt=0)
    max_capital_deployed_pct: Decimal = Field(default=Decimal("100"), gt=0, le=100)
    maker_fee_bps: Decimal = Field(default=Decimal("10"), ge=0)
    taker_fee_bps: Decimal = Field(default=Decimal("10"), ge=0)
    slippage_model: str = Field(default="fixed_percentage")
    slippage_config: dict = Field(default_factory=dict)
    latency_ms: int = Field(default=0, ge=0)
    latency_jitter_ms: int = Field(default=0, ge=0)


class TrailingStopRequest(BaseModel):
    trail_percent: Decimal | None = None
    trail_amount: Decimal | None = None


class PlaceOrderRequest(BaseModel):
    symbol: str = Field(min_length=1)
    side: OrderSide
    order_type: OrderType
    quantity: Decimal = Field(gt=0)
    price: Decimal | None = Field(default=None, gt=0)
    stop_price: Decimal | None = Field(default=None, gt=0)
    trailing_stop: TrailingStopRequest | None = None
    strategy_id: str | None = None
    signal_id: str | None = None


def _not_found(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))


async def _get_account(
    request: Request, db: AsyncSession, user: User, account_id: uuid.UUID
) -> DemoAccount:
    try:
        return await _service(request).get_account(db, user, account_id)
    except DemoAccountNotFoundError as exc:
        raise _not_found(exc) from exc


@router.post("/accounts", status_code=status.HTTP_201_CREATED)
async def create_account(
    request: Request,
    body: CreateDemoAccountRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    account = await _service(request).create_account(
        db,
        user,
        name=body.name,
        base_currency=body.base_currency,
        initial_capital=body.initial_capital,
        max_capital=body.max_capital,
        max_position_size_pct=body.max_position_size_pct,
        max_open_positions=body.max_open_positions,
        max_capital_deployed_pct=body.max_capital_deployed_pct,
        maker_fee_bps=body.maker_fee_bps,
        taker_fee_bps=body.taker_fee_bps,
        slippage_model=body.slippage_model,
        slippage_config=body.slippage_config,
        latency_ms=body.latency_ms,
        latency_jitter_ms=body.latency_jitter_ms,
    )
    return _account_dict(account)


@router.get("/accounts")
async def list_accounts(
    request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    accounts = await _service(request).list_accounts(db, user)
    return {"accounts": [_account_dict(a) for a in accounts]}


@router.get("/accounts/{account_id}")
async def get_account(
    request: Request,
    account_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    account = await _get_account(request, db, user, account_id)
    return _account_dict(account)


@router.post("/accounts/{account_id}/reset")
async def reset_account(
    request: Request,
    account_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        account = await _service(request).reset_account(db, user, account_id)
    except DemoAccountNotFoundError as exc:
        raise _not_found(exc) from exc
    return _account_dict(account)


@router.get("/accounts/{account_id}/portfolio")
async def get_portfolio(
    request: Request,
    account_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    account = await _get_account(request, db, user, account_id)
    state = await _service(request).get_wallet_state(db, account)
    return state.model_dump(mode="json")


@router.get("/accounts/{account_id}/positions")
async def list_positions(
    request: Request,
    account_id: uuid.UUID,
    open_only: bool = True,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    account = await _get_account(request, db, user, account_id)
    positions = await _service(request).list_positions(db, account, open_only=open_only)
    return {"positions": [p.model_dump(mode="json") for p in positions]}


@router.post("/accounts/{account_id}/positions/{symbol}/close")
async def close_position(
    request: Request,
    account_id: uuid.UUID,
    symbol: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await _get_account(request, db, user, account_id)
    try:
        outcome = await _service(request).close_position(db, user, account_id, symbol)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {
        "order": outcome.order.model_dump(mode="json"),
        "fills": [f.model_dump(mode="json") for f in outcome.fills],
    }


@router.get("/accounts/{account_id}/orders")
async def list_orders(
    request: Request,
    account_id: uuid.UUID,
    symbol: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    account = await _get_account(request, db, user, account_id)
    orders = await _service(request).list_orders(db, account, symbol=symbol)
    return {"orders": [o.model_dump(mode="json") for o in orders]}


@router.post("/accounts/{account_id}/orders", status_code=status.HTTP_201_CREATED)
async def place_order(
    request: Request,
    account_id: uuid.UUID,
    body: PlaceOrderRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await _get_account(request, db, user, account_id)
    trailing = None
    if body.trailing_stop is not None:
        ref = body.price or body.stop_price
        if ref is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="trailing_stop orders require price or stop_price as the initial reference",
            )
        trailing = TrailingStopConfig(
            trail_percent=body.trailing_stop.trail_percent,
            trail_amount=body.trailing_stop.trail_amount,
            high_water_mark=ref,
            current_stop_price=ref,
        )
    try:
        outcome = await _service(request).place_order(
            db,
            user,
            account_id,
            symbol=body.symbol,
            side=body.side,
            order_type=body.order_type,
            quantity=body.quantity,
            price=body.price,
            stop_price=body.stop_price,
            trailing_stop=trailing,
            strategy_id=body.strategy_id,
            signal_id=body.signal_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except TradingHaltedError as exc:
        # 503, not 4xx — this is an operational condition (task spec
        # "BUSINESS CONTINUITY": fail closed), not a malformed request.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=exc.reason
        ) from exc
    return {
        "order": outcome.order.model_dump(mode="json"),
        "fills": [f.model_dump(mode="json") for f in outcome.fills],
        "risk_decision": (
            outcome.risk_decision.model_dump(mode="json") if outcome.risk_decision else None
        ),
    }


@router.post("/accounts/{account_id}/orders/{order_id}/cancel")
async def cancel_order(
    request: Request,
    account_id: uuid.UUID,
    order_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        order = await _service(request).cancel_order(db, user, account_id, order_id)
    except (DemoAccountNotFoundError, DemoOrderNotFoundError) as exc:
        raise _not_found(exc) from exc
    except Exception as exc:  # noqa: BLE001 - invalid transition (e.g. already terminal)
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {"order": order.model_dump(mode="json")}


@router.post("/accounts/{account_id}/orders/evaluate")
async def evaluate_open_orders(
    request: Request,
    account_id: uuid.UUID,
    symbol: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Manually trigger a re-check of open conditional/limit orders for
    `symbol` against the latest market data (task spec §"Stop Loss"/
    §"Take Profit"/§"Trailing Stop"). No background scheduler exists yet —
    see module docstring on `app/services/demo_account_service.py`."""
    account = await _get_account(request, db, user, account_id)
    outcomes = await _service(request).evaluate_open_orders(db, account, symbol)
    return {
        "results": [
            {
                "order": o.order.model_dump(mode="json"),
                "fills": [f.model_dump(mode="json") for f in o.fills],
            }
            for o in outcomes
        ]
    }


@router.get("/accounts/{account_id}/trades")
async def list_trades(
    request: Request,
    account_id: uuid.UUID,
    limit: int = 200,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    account = await _get_account(request, db, user, account_id)
    trades = await _service(request).list_trades(db, account, limit=limit)
    return {"trades": [t.model_dump(mode="json") for t in trades]}
