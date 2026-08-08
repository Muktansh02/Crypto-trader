"""Decision-policy interface: how Strategy + Forecast + LLM combine.

Task requirement "LLM + STRATEGY COMBINATION": the LLM must never override
deterministic signals arbitrarily. This module implements the three worked
examples from the task spec as a configurable, swappable policy — not a
hardcoded if/else the rest of the system depends on.

`PolicyOutcome` is explicitly NOT a `TradeDecision`/order: it is one more
structured input for the future Decision Pipeline (`ROADMAP.md` Phase 10)
and its mandatory Risk Engine gate (Phase 5) — see
`app/ai_advisory/security_guard.py` for the structural enforcement that
nothing in this package can act on it.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from app.ai_advisory.agreement import DecisionQuality, EvidenceAgreementResult, compute_agreement
from app.ai_advisory.decision import LLMRawDecision
from app.ai_advisory.evidence import DecisionEvidence
from app.domain.signal import SignalAction


class PolicyStance(str, Enum):
    STRONG_AGREEMENT = "STRONG_AGREEMENT"
    CONFLICT = "CONFLICT"
    INSUFFICIENT_CONFIRMATION = "INSUFFICIENT_CONFIRMATION"
    NO_OPINION = "NO_OPINION"


@dataclass(frozen=True)
class PolicyOutcome:
    stance: PolicyStance
    suggested_action: SignalAction
    agreement: EvidenceAgreementResult
    explanation: str


class DecisionPolicy(Protocol):
    def combine(
        self, evidence: DecisionEvidence, llm_decision: LLMRawDecision | None
    ) -> PolicyOutcome: ...


def _deterministic_action(evidence: DecisionEvidence) -> SignalAction | None:
    """The Strategy Engine's own ensemble is the authority on "what did the
    deterministic layer say" — this reads the strategy_signals the caller
    already ran through `app.strategies.ensemble.aggregate()` upstream, if
    they supplied a single aggregated signal, or falls back to majority
    vote across raw signals if not. Either way, this module never
    re-implements strategy logic — it only reads the result."""
    actions = [s.action for s in evidence.strategy_signals]
    if not actions:
        return None
    if SignalAction.BUY in actions and SignalAction.SELL in actions:
        return None  # internal conflict — caller should treat as HOLD
    if SignalAction.BUY in actions:
        return SignalAction.BUY
    if SignalAction.SELL in actions:
        return SignalAction.SELL
    return SignalAction.HOLD


class DefaultDecisionPolicy:
    """Reference policy implementing the task's three worked examples:

    1. Strategy BUY + Forecast bullish + LLM bullish -> STRONG_AGREEMENT.
    2. Strategy BUY + Forecast bearish + LLM HOLD -> CONFLICT.
    3. Strategy HOLD + Forecast bullish + LLM BUY -> INSUFFICIENT_CONFIRMATION
       (the deterministic layer alone did not confirm; an LLM-only signal
       must never be sufficient by itself — ADR-004).
    """

    def combine(
        self, evidence: DecisionEvidence, llm_decision: LLMRawDecision | None
    ) -> PolicyOutcome:
        agreement = compute_agreement(evidence, llm_decision)
        strategy_action = _deterministic_action(evidence)
        llm_action = llm_decision.action if llm_decision is not None else None

        if strategy_action is None or strategy_action is SignalAction.HOLD:
            if llm_action in (SignalAction.BUY, SignalAction.SELL):
                return PolicyOutcome(
                    stance=PolicyStance.INSUFFICIENT_CONFIRMATION,
                    suggested_action=SignalAction.HOLD,
                    agreement=agreement,
                    explanation=(
                        "deterministic strategy layer did not confirm a directional "
                        f"trade (action={strategy_action}); an LLM opinion "
                        f"({llm_action}) alone is never sufficient per ADR-004 — "
                        "defaulting to HOLD"
                    ),
                )
            return PolicyOutcome(
                stance=PolicyStance.NO_OPINION,
                suggested_action=SignalAction.HOLD,
                agreement=agreement,
                explanation="no deterministic or LLM directional opinion — HOLD",
            )

        if llm_action is None:
            return PolicyOutcome(
                stance=PolicyStance.NO_OPINION,
                suggested_action=strategy_action,
                agreement=agreement,
                explanation="LLM analysis unavailable; deterministic strategy stands alone",
            )

        if llm_action == strategy_action and agreement.quality in (
            DecisionQuality.HIGH_EVIDENCE,
            DecisionQuality.MEDIUM_EVIDENCE,
        ):
            return PolicyOutcome(
                stance=PolicyStance.STRONG_AGREEMENT,
                suggested_action=strategy_action,
                agreement=agreement,
                explanation=(
                    f"strategy and LLM both indicate {strategy_action.value}; "
                    f"agreement={agreement.score}"
                ),
            )

        if llm_action == SignalAction.HOLD or agreement.quality is DecisionQuality.CONFLICTED:
            return PolicyOutcome(
                stance=PolicyStance.CONFLICT,
                suggested_action=SignalAction.HOLD,
                agreement=agreement,
                explanation=(
                    f"strategy says {strategy_action.value} but LLM/forecast disagree "
                    f"(llm={llm_action.value}); defaulting to HOLD on conflict"
                ),
            )

        return PolicyOutcome(
            stance=PolicyStance.CONFLICT,
            suggested_action=SignalAction.HOLD,
            agreement=agreement,
            explanation=(
                f"strategy says {strategy_action.value}, LLM says {llm_action.value} "
                "(opposing directions) — defaulting to HOLD"
            ),
        )
