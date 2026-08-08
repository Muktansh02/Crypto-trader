from __future__ import annotations

from app.ai_advisory.agreement import DecisionQuality, compute_agreement
from app.ai_advisory.decision import ExpectedDirection, HoldingPeriodBucket, LLMRawDecision
from app.ai_advisory.evidence import (
    DataQualityStatus,
    EvidenceFreshness,
    ForecastEvidence,
    StrategySignalEvidence,
)
from app.domain.signal import SignalAction
from tests.fixtures.sample_evidence import AS_OF, sample_evidence


def _llm_decision(direction: ExpectedDirection) -> LLMRawDecision:
    return LLMRawDecision(
        action=SignalAction.HOLD,
        analysis_confidence=0.5,
        expected_direction=direction,
        market_regime_assessment="x",
        forecast_assessment="x",
        strategy_assessment="x",
        recommended_holding_period=HoldingPeriodBucket.UNKNOWN,
        reasoning_summary="x",
        uncertainty=0.5,
        data_quality=DataQualityStatus.GOOD,
    )


def test_agreement_high_when_strategy_forecast_llm_all_agree() -> None:
    forecast = ForecastEvidence(
        expected_return_pct=1.0,
        direction=SignalAction.BUY,
        uncertainty=0.2,
        horizon_seconds=3600,
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )
    evidence = sample_evidence(forecast=forecast)
    result = compute_agreement(evidence, _llm_decision(ExpectedDirection.UP))
    assert result.score == 1.0
    assert result.quality is DecisionQuality.HIGH_EVIDENCE
    assert "llm" in result.agreeing_sources


def test_agreement_conflicted_when_sources_split_evenly() -> None:
    forecast = ForecastEvidence(
        expected_return_pct=-1.0,
        direction=SignalAction.SELL,
        uncertainty=0.2,
        horizon_seconds=3600,
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )
    evidence = sample_evidence(forecast=forecast)  # strategy signal defaults to BUY
    result = compute_agreement(evidence, None)
    assert result.quality is DecisionQuality.CONFLICTED


def test_agreement_insufficient_data_when_no_opinions() -> None:
    evidence = sample_evidence(strategy_signals=())
    result = compute_agreement(evidence, None)
    assert result.quality is DecisionQuality.INSUFFICIENT_DATA
    assert result.score == 0.0


def test_agreement_ignores_hold_signals_as_non_directional() -> None:
    hold_signal_evidence = StrategySignalEvidence(
        strategy_id="dca",
        strategy_version="v1",
        action=SignalAction.HOLD,
        strength=0.1,
        confidence=0.1,
        reason="warm-up",
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )
    evidence = sample_evidence(strategy_signals=(hold_signal_evidence,))
    result = compute_agreement(evidence, None)
    assert result.quality is DecisionQuality.INSUFFICIENT_DATA
