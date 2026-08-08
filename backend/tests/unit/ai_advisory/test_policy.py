from __future__ import annotations

from app.ai_advisory.decision import ExpectedDirection, HoldingPeriodBucket, LLMRawDecision
from app.ai_advisory.evidence import (
    DataQualityStatus,
    EvidenceFreshness,
    ForecastEvidence,
    StrategySignalEvidence,
)
from app.ai_advisory.policy import DefaultDecisionPolicy, PolicyStance
from app.domain.signal import SignalAction
from tests.fixtures.sample_evidence import AS_OF, sample_evidence


def _llm(action: SignalAction, direction: ExpectedDirection) -> LLMRawDecision:
    return LLMRawDecision(
        action=action,
        analysis_confidence=0.6,
        expected_direction=direction,
        market_regime_assessment="x",
        forecast_assessment="x",
        strategy_assessment="x",
        recommended_holding_period=HoldingPeriodBucket.UNKNOWN,
        reasoning_summary="x",
        uncertainty=0.4,
        data_quality=DataQualityStatus.GOOD,
    )


def _forecast(direction: SignalAction) -> ForecastEvidence:
    return ForecastEvidence(
        expected_return_pct=1.0 if direction is SignalAction.BUY else -1.0,
        direction=direction,
        uncertainty=0.2,
        horizon_seconds=3600,
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )


def test_strategy_buy_forecast_bullish_llm_bullish_is_strong_agreement() -> None:
    """Task worked example #1."""
    evidence = sample_evidence(forecast=_forecast(SignalAction.BUY))
    outcome = DefaultDecisionPolicy().combine(
        evidence, _llm(SignalAction.BUY, ExpectedDirection.UP)
    )
    assert outcome.stance is PolicyStance.STRONG_AGREEMENT
    assert outcome.suggested_action is SignalAction.BUY


def test_strategy_buy_forecast_bearish_llm_hold_is_conflict() -> None:
    """Task worked example #2."""
    evidence = sample_evidence(forecast=_forecast(SignalAction.SELL))  # strategy default is BUY
    outcome = DefaultDecisionPolicy().combine(
        evidence, _llm(SignalAction.HOLD, ExpectedDirection.DOWN)
    )
    assert outcome.stance is PolicyStance.CONFLICT
    assert outcome.suggested_action is SignalAction.HOLD


def test_strategy_hold_forecast_bullish_llm_buy_is_insufficient_confirmation() -> None:
    """Task worked example #3: an LLM-only BUY must never be sufficient
    (ADR-004) — the deterministic layer's HOLD wins and stays HOLD."""
    hold_signal = StrategySignalEvidence(
        strategy_id="mean-reversion",
        strategy_version="v1",
        action=SignalAction.HOLD,
        strength=0.2,
        confidence=0.2,
        reason="no setup",
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )
    evidence = sample_evidence(
        strategy_signals=(hold_signal,), forecast=_forecast(SignalAction.BUY)
    )
    outcome = DefaultDecisionPolicy().combine(
        evidence, _llm(SignalAction.BUY, ExpectedDirection.UP)
    )
    assert outcome.stance is PolicyStance.INSUFFICIENT_CONFIRMATION
    assert outcome.suggested_action is SignalAction.HOLD


def test_internally_conflicting_strategy_signals_default_to_hold() -> None:
    buy_signal = StrategySignalEvidence(
        strategy_id="trend-following",
        strategy_version="v1",
        action=SignalAction.BUY,
        strength=0.6,
        confidence=0.6,
        reason="x",
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )
    sell_signal = StrategySignalEvidence(
        strategy_id="mean-reversion",
        strategy_version="v1",
        action=SignalAction.SELL,
        strength=0.6,
        confidence=0.6,
        reason="x",
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )
    evidence = sample_evidence(strategy_signals=(buy_signal, sell_signal))
    outcome = DefaultDecisionPolicy().combine(evidence, None)
    assert outcome.suggested_action is SignalAction.HOLD


def test_llm_never_upgrades_a_hold_with_no_llm_opinion() -> None:
    evidence = sample_evidence(strategy_signals=())
    outcome = DefaultDecisionPolicy().combine(evidence, None)
    assert outcome.stance is PolicyStance.NO_OPINION
    assert outcome.suggested_action is SignalAction.HOLD
