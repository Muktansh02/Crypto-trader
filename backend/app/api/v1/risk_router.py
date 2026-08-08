"""Risk Engine API router: config/profile, evaluate, exposure, circuit
breakers, emergency stop, kill switch, events.

No persistence -- a single process-lifetime `RiskEngine` instance backs
every endpoint (mirrors `app/api/v1/router.py`'s in-memory scope for the
Strategy Engine). See `docs/risk-engine.md` Sec 13 and `API_REFERENCE.md`
Sec 6 for the documented limitation.

Admin auth (DECISIONS.md ADR-032, task spec "ADMIN OPERATIONS"): every
endpoint that *changes* risk state (profile/config, circuit-breaker reset,
emergency stop, kill switch, drawdown reset) now requires an authenticated
user — these were previously reachable by anyone. Read-only/observability
endpoints (`GET /config`, `/exposure`, `/circuit-breakers`, `/events/*`) and
`POST /evaluate`/`/equity`/`/exits` (evaluation/state-recording calls a
future automated Decision Pipeline will make, not operator config changes)
remain open, consistent with this router's existing unauthenticated,
in-process scope — see `docs/risk-engine.md` Sec 13.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_current_user, require_authenticated_token
from app.db.models import User
from app.domain.position import PendingOrderState, PositionSide, PositionState
from app.domain.risk import CircuitBreakerType, RiskDecision
from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength
from app.risk import config as risk_config
from app.risk.context import RiskDecisionContext
from app.risk.pipeline import RiskEngine
from app.strategies.market_types import Timeframe

from . import risk_schemas as schemas

router = APIRouter(prefix="/api/v1/risk")

_engine: RiskEngine | None = None


def get_engine() -> RiskEngine:
    global _engine
    if _engine is None:
        _engine = RiskEngine(config=risk_config.default_safe(100_000.0))
    return _engine


def reset_engine_for_tests(engine: RiskEngine | None = None) -> None:
    """Test-only hook so each API test starts from a clean engine instance."""
    global _engine
    _engine = engine


def _signal_from_in(payload: schemas.SignalIn) -> Signal:
    try:
        action = SignalAction(payload.action)
        regime = MarketRegime(payload.regime)
        timeframe = Timeframe(payload.timeframe)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return Signal(
        timestamp=payload.timestamp,
        market=payload.market,
        timeframe=timeframe,
        strategy_id=payload.strategy_id,
        strategy_version=payload.strategy_version,
        action=action,
        strength=SignalStrength(strength=payload.strength, model_confidence=payload.confidence),
        entry_zone=payload.entry_zone,
        stop_loss=payload.stop_loss,
        take_profit=payload.take_profit,
        regime=regime,
        reason=payload.reason,
        data_timestamp=payload.data_timestamp,
    )


def _position_from_in(payload: schemas.PositionIn) -> PositionState:
    try:
        side = PositionSide(payload.side)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return PositionState(
        market=payload.market,
        side=side,
        quantity=payload.quantity,
        average_entry_price=payload.average_entry_price,
        pending_order=PendingOrderState.NONE,
        allocated_fraction=payload.allocated_fraction,
    )


def _config_out(cfg: risk_config.RiskConfiguration) -> dict[str, object]:
    return dataclasses.asdict(cfg)


@router.get("/config")
def get_config() -> dict[str, object]:
    return _config_out(get_engine().config)


@router.post("/config/profile")
def set_profile(
    request: schemas.ProfileRequest, user: User = Depends(get_current_user)
) -> dict[str, object]:
    factories = {
        "CONSERVATIVE": risk_config.conservative,
        "BALANCED": risk_config.balanced,
        "AGGRESSIVE": risk_config.aggressive,
    }
    factory = factories.get(request.profile.upper())
    if factory is None:
        raise HTTPException(status_code=400, detail=f"unknown profile {request.profile!r}")
    engine = get_engine()
    try:
        fresh = factory(request.total_capital, actor=request.actor, reason=request.reason)
        new_cfg = dataclasses.replace(
            fresh,
            version=engine.config.version + 1,
            created_at=engine.config.created_at,
            updated_at=datetime.now(UTC),
            actor=request.actor,
            change_reason=request.reason,
        )
        engine.update_config(new_cfg, actor=request.actor, reason=request.reason)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _config_out(engine.config)


@router.post("/evaluate", response_model=RiskDecision)
def evaluate(request: schemas.EvaluateRequest) -> RiskDecision:
    engine = get_engine()
    signal = _signal_from_in(request.signal)
    position = _position_from_in(request.position)
    try:
        ctx = RiskDecisionContext(
            as_of=request.as_of,
            strategy_id=request.strategy_id,
            signal=signal,
            position=position,
            current_price=request.current_price,
            entry_price=request.entry_price,
            recent_volume=request.recent_volume,
            spread_abs=request.spread_abs,
            spread_pct=request.spread_pct,
            expected_slippage_pct=request.expected_slippage_pct,
            atr=request.atr,
            atr_pct=request.atr_pct,
            evidence_agreement_score=request.evidence_agreement_score,
            requested_capital=request.requested_capital,
            market_data_timestamp=request.market_data_timestamp,
            portfolio_state_timestamp=request.portfolio_state_timestamp,
            forecast_timestamp=request.forecast_timestamp,
            llm_timestamp=request.llm_timestamp,
            orderbook_timestamp=request.orderbook_timestamp,
            correlated_markets=request.correlated_markets,
            correlation_scores=request.correlation_scores,
            allow_missing_stop_loss=request.allow_missing_stop_loss,
            portfolio_state_consistent=request.portfolio_state_consistent,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return engine.evaluate(ctx)


@router.get("/exposure")
def get_exposure() -> dict[str, object]:
    engine = get_engine()
    state = engine.state
    with state.lock:
        return {
            "gross_exposure": state.positions.gross_exposure,
            "asset_exposure": dict(state.positions.exposure_by_asset),
            "strategy_exposure": dict(state.positions.exposure_by_strategy),
            "available_capital": state.capital.available(),
            "reserved_capital": state.capital.reserved(),
            "total_capital": state.capital.total,
            "open_position_count": state.positions.total_open_positions,
            "realized_pnl_today": state.loss_limits.realized_pnl_today,
            "realized_pnl_week": state.loss_limits.realized_pnl_week,
            "peak_equity": state.drawdown.peak_equity,
            "current_equity": state.drawdown.current_equity,
            "drawdown_pct": state.drawdown.drawdown_pct,
            "drawdown_halted": state.drawdown.halted,
        }


@router.get("/circuit-breakers")
def list_circuit_breakers() -> list[dict[str, object]]:
    engine = get_engine()
    return [s.model_dump() for s in engine.state.circuit_breakers.all_states()]


@router.post("/circuit-breakers/{breaker_type}/reset")
def reset_circuit_breaker(
    breaker_type: str,
    request: schemas.CircuitBreakerResetRequest,
    user: User = Depends(get_current_user),
) -> dict[str, object]:
    engine = get_engine()
    try:
        bt = CircuitBreakerType(breaker_type)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    engine.reset_circuit_breaker(bt, reason=request.reason, at=request.at)
    return engine.state.circuit_breakers.state(bt).model_dump()


@router.get("/emergency-stop")
def get_emergency_stop() -> dict[str, object]:
    engine = get_engine()
    return {"active": engine.state.emergency_stop.active}


@router.post("/emergency-stop")
def set_emergency_stop(
    request: schemas.EmergencyStopRequest,
    _subject: str = Depends(require_authenticated_token),
) -> dict[str, object]:
    engine = get_engine()
    now = datetime.now(UTC)
    if request.activate:
        engine.activate_emergency_stop(actor=request.actor, reason=request.reason, at=now)
    else:
        engine.deactivate_emergency_stop(actor=request.actor, reason=request.reason, at=now)
    return {"active": engine.state.emergency_stop.active}


@router.get("/kill-switch")
def get_kill_switch() -> dict[str, object]:
    return {"enabled": get_engine().state.kill_switch.enabled}


@router.post("/kill-switch")
def set_kill_switch(
    request: schemas.KillSwitchRequest,
    _subject: str = Depends(require_authenticated_token),
) -> dict[str, object]:
    engine = get_engine()
    if request.enabled:
        engine.enable_kill_switch()
    else:
        engine.disable_kill_switch()
    return {"enabled": engine.state.kill_switch.enabled}


@router.post("/equity")
def update_equity(request: schemas.EquityUpdateRequest) -> dict[str, object]:
    engine = get_engine()
    engine.update_equity(request.equity, at=request.at)
    return {
        "current_equity": engine.state.drawdown.current_equity,
        "peak_equity": engine.state.drawdown.peak_equity,
        "drawdown_pct": engine.state.drawdown.drawdown_pct,
        "halted": engine.state.drawdown.halted,
    }


@router.post("/drawdown/reset")
def reset_drawdown(
    actor: str, reason: str, user: User = Depends(get_current_user)
) -> dict[str, object]:
    engine = get_engine()
    engine.reset_drawdown_halt(actor=actor, reason=reason)
    return {"halted": engine.state.drawdown.halted}


@router.post("/exits")
def record_exit(request: schemas.RecordExitRequest) -> dict[str, object]:
    engine = get_engine()
    engine.record_exit(
        market=request.market,
        strategy_id=request.strategy_id,
        exit_notional=request.exit_notional,
        realized_pnl=request.realized_pnl,
        at=request.at,
        was_stop_loss=request.was_stop_loss,
        reservation_id=request.reservation_id,
    )
    return {"status": "recorded"}


@router.get("/events/decisions", response_model=list[RiskDecision])
def list_decisions(limit: int = 50) -> list[RiskDecision]:
    return list(get_engine().audit_log.decisions(limit=limit))


@router.get("/events/rejected", response_model=list[RiskDecision])
def list_rejected(limit: int = 50) -> list[RiskDecision]:
    return list(get_engine().audit_log.rejected_decisions(limit=limit))


@router.get("/events/reduced", response_model=list[RiskDecision])
def list_reduced(limit: int = 50) -> list[RiskDecision]:
    return list(get_engine().audit_log.reduced_decisions(limit=limit))


@router.get("/events/circuit-breakers")
def list_circuit_breaker_events() -> list[dict[str, object]]:
    return [e.model_dump() for e in get_engine().audit_log.circuit_breaker_events()]


@router.get("/events/emergency-stop")
def list_emergency_stop_events() -> list[dict[str, object]]:
    return [e.model_dump() for e in get_engine().audit_log.emergency_stop_events()]


@router.get("/events/config-changes")
def list_config_change_events() -> list[dict[str, object]]:
    return [e.model_dump() for e in get_engine().audit_log.config_changes()]
