"""Public market-data endpoints (still behind auth per API_REFERENCE.md
conventions — every non-`/auth`, non-`/health` endpoint requires a bearer
token in this platform, even where the underlying exchange data is public).
"""

from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.api.deps import get_current_user
from app.api.v1.exchange import _map_exchange_error
from app.db.models import User
from app.domain.errors import ExchangeError
from app.domain.market import CandleInterval

router = APIRouter(prefix="/market", tags=["market"])


@router.get("/symbols")
async def list_markets(request: Request, _user: User = Depends(get_current_user)) -> dict:
    client = request.app.state.market_client
    try:
        markets = await client.get_markets()
    except ExchangeError as exc:
        raise _map_exchange_error(exc) from exc
    return {"markets": [m.model_dump(mode="json") for m in markets]}


@router.get("/symbols/{symbol}")
async def market_details(
    request: Request, symbol: str, _user: User = Depends(get_current_user)
) -> dict:
    client = request.app.state.market_client
    try:
        market = await client.get_market_details(symbol)
    except ExchangeError as exc:
        raise _map_exchange_error(exc) from exc
    return market.model_dump(mode="json")


@router.get("/ticker/{symbol}")
async def ticker(request: Request, symbol: str, _user: User = Depends(get_current_user)) -> dict:
    client = request.app.state.market_client
    try:
        t = await client.get_ticker(symbol)
    except ExchangeError as exc:
        raise _map_exchange_error(exc) from exc
    return t.model_dump(mode="json")


@router.get("/orderbook/{symbol}")
async def orderbook(
    request: Request,
    symbol: str,
    depth: int = Query(default=50, ge=1, le=200),
    _user: User = Depends(get_current_user),
) -> dict:
    client = request.app.state.market_client
    try:
        book = await client.get_order_book(symbol, depth)
    except ExchangeError as exc:
        raise _map_exchange_error(exc) from exc
    return book.model_dump(mode="json")


@router.get("/trades/{symbol}")
async def recent_trades(
    request: Request,
    symbol: str,
    limit: int = Query(default=50, ge=1, le=500),
    _user: User = Depends(get_current_user),
) -> dict:
    client = request.app.state.market_client
    try:
        trades = await client.get_recent_trades(symbol, limit)
    except ExchangeError as exc:
        raise _map_exchange_error(exc) from exc
    return {"trades": [t.model_dump(mode="json") for t in trades]}


@router.get("/candles")
async def candles(
    request: Request,
    symbol: str,
    interval: CandleInterval,
    start: dt.datetime,
    end: dt.datetime,
    _user: User = Depends(get_current_user),
) -> dict:
    if start >= end:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="start must be before end"
        )
    client = request.app.state.market_client
    try:
        result = await client.get_candles(symbol, interval, start, end)
    except ExchangeError as exc:
        raise _map_exchange_error(exc) from exc
    return {"candles": [c.model_dump(mode="json") for c in result]}
