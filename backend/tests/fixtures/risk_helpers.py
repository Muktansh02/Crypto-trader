"""Shared builders for Risk Engine tests -- keeps individual test files
terse while every test still constructs real domain objects (no mocking of
`Signal`/`PositionState`, consistent with the Strategy Engine's test style).
"""

from __future__ import annotations

from datetime import UTC, datetime

from app.domain.position import PositionSide, PositionState, flat_position
from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength
from app.risk.context import RiskDecisionContext
from app.strategies.market_types import Timeframe

EPOCH = datetime(2024, 1, 1, 12, 0, 0, tzinfo=UTC)


def make_signal(
    *,
    market: str = "BTC/USDT",
    action: SignalAction = SignalAction.BUY,
    strategy_id: str = "trend-following",
    strength: float = 0.8,
    confidence: float = 0.8,
    stop_loss: float | None = 95.0,
    take_profit: float | None = 110.0,
    regime: MarketRegime = MarketRegime.TRENDING_UP,
    timestamp: datetime = EPOCH,
    data_timestamp: datetime | None = None,
) -> Signal:
    return Signal(
        timestamp=timestamp,
        market=market,
        timeframe=Timeframe.H1,
        strategy_id=strategy_id,
        strategy_version="v1",
        action=action,
        strength=SignalStrength(strength=strength, model_confidence=confidence),
        stop_loss=stop_loss,
        take_profit=take_profit,
        regime=regime,
        reason="test signal",
        data_timestamp=data_timestamp or timestamp,
    )


def make_position(
    *, market: str = "BTC/USDT", side: PositionSide = PositionSide.FLAT, quantity: float = 0.0
) -> PositionState:
    if side is PositionSide.FLAT:
        return flat_position(market)
    return PositionState(market=market, side=side, quantity=quantity, average_entry_price=100.0)


def make_context(
    *,
    signal: Signal | None = None,
    position: PositionState | None = None,
    strategy_id: str = "trend-following",
    current_price: float = 100.0,
    entry_price: float | None = None,
    as_of: datetime = EPOCH,
    market_data_timestamp: datetime | None = None,
    portfolio_state_timestamp: datetime | None = None,
    requested_capital: float | None = None,
    atr: float | None = 1.5,
    atr_pct: float | None = 1.5,
    recent_volume: float | None = 1_000_000.0,
    spread_pct: float | None = 0.05,
    spread_abs: float | None = 0.05,
    evidence_agreement_score: float | None = None,
    allow_missing_stop_loss: bool = False,
    correlated_markets: tuple[str, ...] = (),
    correlation_scores: dict[str, float] | None = None,
) -> RiskDecisionContext:
    sig = signal or make_signal(timestamp=as_of, data_timestamp=as_of)
    pos = position if position is not None else flat_position(sig.market)
    return RiskDecisionContext(
        as_of=as_of,
        strategy_id=strategy_id,
        signal=sig,
        position=pos,
        current_price=current_price,
        entry_price=entry_price,
        recent_volume=recent_volume,
        spread_abs=spread_abs,
        spread_pct=spread_pct,
        atr=atr,
        atr_pct=atr_pct,
        evidence_agreement_score=evidence_agreement_score,
        requested_capital=requested_capital,
        market_data_timestamp=market_data_timestamp or as_of,
        portfolio_state_timestamp=portfolio_state_timestamp or as_of,
        allow_missing_stop_loss=allow_missing_stop_loss,
        correlated_markets=correlated_markets,
        correlation_scores=correlation_scores or {},
    )
