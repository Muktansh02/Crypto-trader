"""Market Replay session API (task spec §"Market Replay", §"Replay Speed")."""

from __future__ import annotations

import datetime as dt
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.db.models import MarketReplaySession, User
from app.domain.market import CandleInterval
from app.services.demo_account_service import DemoAccountNotFoundError
from app.services.replay_service import ReplayService, ReplaySessionNotFoundError

router = APIRouter(prefix="/replay", tags=["replay"])

VALID_SPEEDS = {"paused", "1x", "2x", "5x", "10x", "50x", "100x", "max"}


def _service(request: Request) -> ReplayService:
    return request.app.state.replay_service


class CreateReplaySessionRequest(BaseModel):
    demo_account_id: uuid.UUID
    symbol: str = Field(min_length=1)
    interval: CandleInterval
    start: dt.datetime
    end: dt.datetime
    exchange: str = "coindcx"


class AdvanceReplayRequest(BaseModel):
    bars: int | None = Field(default=None, gt=0)


class SetSpeedRequest(BaseModel):
    speed: str


def _session_dict(row: MarketReplaySession) -> dict:
    return {
        "id": str(row.id),
        "demo_account_id": str(row.demo_account_id) if row.demo_account_id else None,
        "symbol": row.symbol,
        "interval": row.interval,
        "exchange": row.exchange,
        "start_time": row.start_time.isoformat(),
        "end_time": row.end_time.isoformat(),
        "initial_capital": str(row.initial_capital),
        "speed": row.speed,
        "status": row.status,
        "cursor_index": row.cursor_index,
    }


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def create_session(
    request: Request,
    body: CreateReplaySessionRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        row = await _service(request).create_session(
            db,
            user,
            demo_account_id=body.demo_account_id,
            symbol=body.symbol,
            interval=body.interval,
            start=body.start,
            end=body.end,
            exchange=body.exchange,
        )
    except DemoAccountNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _session_dict(row)


@router.get("/sessions")
async def list_sessions(
    request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> dict:
    rows = await _service(request).list_sessions(db, user)
    return {"sessions": [_session_dict(r) for r in rows]}


@router.get("/sessions/{replay_id}")
async def get_session(
    request: Request,
    replay_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        row = await _service(request).get_session(db, user, replay_id)
    except ReplaySessionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _session_dict(row)


@router.post("/sessions/{replay_id}/speed")
async def set_speed(
    request: Request,
    replay_id: uuid.UUID,
    body: SetSpeedRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if body.speed not in VALID_SPEEDS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"speed must be one of {sorted(VALID_SPEEDS)}",
        )
    try:
        row = await _service(request).set_speed(db, user, replay_id, body.speed)
    except ReplaySessionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _session_dict(row)


@router.post("/sessions/{replay_id}/pause")
async def pause_session(
    request: Request,
    replay_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        row = await _service(request).pause(db, user, replay_id)
    except ReplaySessionNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return _session_dict(row)


@router.post("/sessions/{replay_id}/advance")
async def advance_session(
    request: Request,
    replay_id: uuid.UUID,
    body: AdvanceReplayRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Advances the replay by `bars` bars (defaults to a count derived from
    the session's configured speed) — task spec §"Replay Speed": Resume."""
    try:
        result = await _service(request).advance(db, user, replay_id, bars=body.bars)
    except (ReplaySessionNotFoundError, DemoAccountNotFoundError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return result
