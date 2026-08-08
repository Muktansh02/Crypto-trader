"""Autonomous Demo Trading Orchestrator control API. Every bot is
DEMO-ONLY — see `app/orchestrator/safety.py::assert_demo_only`, called on
every `start()`. Bots are held in-process only (`request.app.state`), not
persisted — a process restart loses running bots but never demo account
state (that's all DB-backed, see `docs/autonomous-demo.md`).
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.db import demo_repository as demo_repo
from app.db.models import User
from app.orchestrator.config import BotConfig, MarketConfig
from app.orchestrator.trading_orchestrator import TradingOrchestrator
from app.risk.config import default_safe
from app.risk.pipeline import RiskEngine
from app.services.demo_account_service import DemoAccountNotFoundError
from app.strategies.market_types import Timeframe

router = APIRouter(prefix="/orchestrator", tags=["orchestrator"])


def _registry(request: Request) -> dict[str, TradingOrchestrator]:
    return request.app.state.orchestrator_registry


class MarketConfigIn(BaseModel):
    market: str
    timeframes: list[Timeframe] = Field(default_factory=lambda: [Timeframe.H1])
    enabled: bool = True
    min_liquidity_volume: float = Field(default=0.0, ge=0)
    max_spread_pct: float = Field(default=0.5, gt=0)


class CreateBotIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    demo_account_id: uuid.UUID
    markets: list[MarketConfigIn] = Field(min_length=1)
    strategy_ids: list[str] = Field(min_length=1)
    poll_interval_seconds: float = Field(default=30.0, ge=5.0, le=3600.0)
    position_monitor_interval_seconds: float = Field(default=15.0, ge=5.0, le=600.0)
    reconciliation_interval_seconds: float = Field(default=300.0, ge=30.0, le=3600.0)
    use_forecast: bool = True
    use_ai_advisory: bool = True
    max_trades_per_day: int = Field(default=20, ge=0, le=1000)
    cooldown_seconds_after_exit: float = Field(default=300.0, ge=0.0, le=86400.0)
    initial_risk_capital: float = Field(default=100_000.0, gt=0)


class EmergencyStopIn(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


def _bot_summary(bot_id: str, orchestrator: TradingOrchestrator) -> dict:
    return {
        "bot_id": bot_id,
        "name": orchestrator.config.name,
        "demo_account_id": str(orchestrator.config.demo_account_id),
        "markets": list(orchestrator.health.markets),
        "health": orchestrator.health.to_dict(),
    }


def _get_owned_bot(
    registry: dict[str, TradingOrchestrator], bot_id: str, user: User
) -> TradingOrchestrator:
    orchestrator = registry.get(bot_id)
    if orchestrator is None or orchestrator.owner_id != user.id:
        raise HTTPException(status_code=404, detail="bot not found")
    return orchestrator


@router.post("/bots", status_code=status.HTTP_201_CREATED)
async def create_bot(
    body: CreateBotIn,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
):
    demo_service = request.app.state.demo_account_service
    try:
        account = await demo_service.get_account(session, user, body.demo_account_id)
    except DemoAccountNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    config = BotConfig(
        name=body.name,
        demo_account_id=account.id,
        markets=tuple(
            MarketConfig(
                market=m.market,
                timeframes=tuple(m.timeframes),
                enabled=m.enabled,
                min_liquidity_volume=m.min_liquidity_volume,
                max_spread_pct=m.max_spread_pct,
            )
            for m in body.markets
        ),
        strategy_ids=tuple(body.strategy_ids),
        poll_interval_seconds=body.poll_interval_seconds,
        position_monitor_interval_seconds=body.position_monitor_interval_seconds,
        reconciliation_interval_seconds=body.reconciliation_interval_seconds,
        use_forecast=body.use_forecast,
        use_ai_advisory=body.use_ai_advisory,
        max_trades_per_day=body.max_trades_per_day,
        cooldown_seconds_after_exit=body.cooldown_seconds_after_exit,
        created_by=str(user.id),
    )
    risk_engine = RiskEngine(config=default_safe(body.initial_risk_capital, actor=str(user.id)))
    orchestrator = TradingOrchestrator(
        config=config,
        settings=request.app.state.settings,
        session_factory=request.app.state.session_factory,
        demo_account_service=demo_service,
        risk_engine=risk_engine,
        market_client=request.app.state.market_client,
        owner=user,
        forecasting_service=request.app.state.forecasting_service,
        # AI Advisory engine wiring is opt-in follow-up — see docs/autonomous-demo.md.
        ai_engine=None,
    )
    _registry(request)[config.bot_id] = orchestrator
    return _bot_summary(config.bot_id, orchestrator)


@router.get("/bots")
async def list_bots(request: Request, user: User = Depends(get_current_user)):
    registry = _registry(request)
    return {
        "bots": [_bot_summary(bot_id, o) for bot_id, o in registry.items() if o.owner_id == user.id]
    }


@router.get("/bots/{bot_id}")
async def get_bot(bot_id: str, request: Request, user: User = Depends(get_current_user)):
    orchestrator = _get_owned_bot(_registry(request), bot_id, user)
    return _bot_summary(bot_id, orchestrator)


@router.post("/bots/{bot_id}/start")
async def start_bot(bot_id: str, request: Request, user: User = Depends(get_current_user)):
    orchestrator = _get_owned_bot(_registry(request), bot_id, user)
    try:
        await orchestrator.start()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _bot_summary(bot_id, orchestrator)


@router.post("/bots/{bot_id}/pause")
async def pause_bot(bot_id: str, request: Request, user: User = Depends(get_current_user)):
    orchestrator = _get_owned_bot(_registry(request), bot_id, user)
    try:
        await orchestrator.pause()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _bot_summary(bot_id, orchestrator)


@router.post("/bots/{bot_id}/resume")
async def resume_bot(bot_id: str, request: Request, user: User = Depends(get_current_user)):
    orchestrator = _get_owned_bot(_registry(request), bot_id, user)
    try:
        await orchestrator.resume()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return _bot_summary(bot_id, orchestrator)


@router.post("/bots/{bot_id}/stop")
async def stop_bot(bot_id: str, request: Request, user: User = Depends(get_current_user)):
    orchestrator = _get_owned_bot(_registry(request), bot_id, user)
    await orchestrator.stop()
    return _bot_summary(bot_id, orchestrator)


@router.post("/bots/{bot_id}/emergency-stop")
async def emergency_stop_bot(
    bot_id: str,
    body: EmergencyStopIn,
    request: Request,
    user: User = Depends(get_current_user),
):
    orchestrator = _get_owned_bot(_registry(request), bot_id, user)
    await orchestrator.emergency_stop(actor=str(user.id), reason=body.reason)
    return _bot_summary(bot_id, orchestrator)


@router.post("/bots/{bot_id}/reset-emergency-stop")
async def reset_emergency_stop_bot(
    bot_id: str,
    body: EmergencyStopIn,
    request: Request,
    user: User = Depends(get_current_user),
):
    orchestrator = _get_owned_bot(_registry(request), bot_id, user)
    await orchestrator.reset_emergency_stop(actor=str(user.id), reason=body.reason)
    return _bot_summary(bot_id, orchestrator)


@router.get("/bots/{bot_id}/decisions")
async def list_bot_decisions(
    bot_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
    limit: int = 50,
):
    orchestrator = _get_owned_bot(_registry(request), bot_id, user)
    events = await demo_repo.list_execution_events(
        session,
        account_id=orchestrator.config.demo_account_id,
        event_type="decision_pipeline_evaluated",
        limit=min(limit, 200),
    )
    return {
        "decisions": [{"id": str(e.id), "time": e.time.isoformat(), **e.payload} for e in events]
    }
