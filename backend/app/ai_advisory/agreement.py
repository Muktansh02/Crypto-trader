"""Cross-source agreement scoring and decision-quality classification.

Task requirement "EVIDENCE AGREEMENT": a neutral `EvidenceAgreementScore` —
explicitly NOT called "probability of profit" — measuring how much
strategies, forecast, regime, and the LLM assessment agree with each other.

Task requirement "DECISION QUALITY": a separate, structural classification
(`HIGH_EVIDENCE` / `MEDIUM_EVIDENCE` / `LOW_EVIDENCE` / `CONFLICTED` /
`INSUFFICIENT_DATA`) driven by data completeness/conflict, independent of
the LLM's own self-reported confidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from app.ai_advisory.decision import LLMRawDecision
from app.ai_advisory.evidence import DataQualityStatus, DecisionEvidence
from app.domain.signal import SignalAction


class DecisionQuality(str, Enum):
    HIGH_EVIDENCE = "HIGH_EVIDENCE"
    MEDIUM_EVIDENCE = "MEDIUM_EVIDENCE"
    LOW_EVIDENCE = "LOW_EVIDENCE"
    CONFLICTED = "CONFLICTED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


@dataclass(frozen=True)
class EvidenceAgreementResult:
    """`score` in [0, 1]: fraction of independent, opinionated sources
    (strategies + forecast + LLM) that agree on a direction. Explicitly a
    neutral agreement measure, never a probability estimate."""

    score: float
    agreeing_sources: tuple[str, ...]
    disagreeing_sources: tuple[str, ...]
    quality: DecisionQuality


def _direction_of_action(action: SignalAction) -> str | None:
    if action is SignalAction.BUY:
        return "UP"
    if action is SignalAction.SELL:
        return "DOWN"
    return None  # HOLD/CLOSE express no directional opinion


def compute_agreement(
    evidence: DecisionEvidence, llm_decision: LLMRawDecision | None
) -> EvidenceAgreementResult:
    opinions: dict[str, str] = {}

    for s in evidence.strategy_signals:
        direction = _direction_of_action(s.action)
        if direction is not None:
            opinions[f"strategy:{s.strategy_id}"] = direction

    if evidence.forecast is not None:
        forecast_direction = _direction_of_action(evidence.forecast.direction)
        if forecast_direction is not None:
            opinions["forecast"] = forecast_direction

    if llm_decision is not None and llm_decision.expected_direction.value in ("UP", "DOWN"):
        opinions["llm"] = llm_decision.expected_direction.value

    if not opinions:
        return EvidenceAgreementResult(
            score=0.0,
            agreeing_sources=(),
            disagreeing_sources=(),
            quality=DecisionQuality.INSUFFICIENT_DATA,
        )

    up_sources = tuple(k for k, v in opinions.items() if v == "UP")
    down_sources = tuple(k for k, v in opinions.items() if v == "DOWN")
    majority_sources = up_sources if len(up_sources) >= len(down_sources) else down_sources
    minority_sources = down_sources if majority_sources is up_sources else up_sources

    score = len(majority_sources) / len(opinions)
    quality = _classify_quality(
        evidence=evidence,
        opinion_count=len(opinions),
        agreeing=len(majority_sources),
        disagreeing=len(minority_sources),
    )
    return EvidenceAgreementResult(
        score=round(score, 4),
        agreeing_sources=majority_sources,
        disagreeing_sources=minority_sources,
        quality=quality,
    )


def _classify_quality(
    *, evidence: DecisionEvidence, opinion_count: int, agreeing: int, disagreeing: int
) -> DecisionQuality:
    if evidence.data_quality is DataQualityStatus.INSUFFICIENT or opinion_count == 0:
        return DecisionQuality.INSUFFICIENT_DATA
    if disagreeing > 0 and agreeing == disagreeing:
        return DecisionQuality.CONFLICTED
    if evidence.data_quality in (DataQualityStatus.STALE, DataQualityStatus.DEGRADED):
        return DecisionQuality.LOW_EVIDENCE
    if opinion_count >= 3 and disagreeing == 0:
        return DecisionQuality.HIGH_EVIDENCE
    if opinion_count >= 2:
        return DecisionQuality.MEDIUM_EVIDENCE
    return DecisionQuality.LOW_EVIDENCE
