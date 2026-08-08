"""Post-trade analysis.

Task requirement "POST-TRADE ANALYSIS": after a demo trade closes, given the
original evidence, the original decision, and the actual outcome, ask the
LLM what happened and whether the original analysis held up. This produces
a NEW, separate record — it never rewrites `LLMDecisionContext` (frozen
Pydantic models make that structurally impossible) and is explicitly not
allowed to be treated as ground truth about the original decision, only a
research annotation.

Deliberately reuses `engine.EngineDependencies` (budget/rate-limiter/
provider) rather than introducing a parallel cost-control stack — post-trade
analysis calls are real LLM spend too.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from app.ai_advisory.audit import DecisionOutcome
from app.ai_advisory.budget import BudgetGuard
from app.ai_advisory.cost import estimate_cost, estimate_pre_call_cost
from app.ai_advisory.decision import LLMDecisionContext
from app.ai_advisory.errors import (
    BudgetExceededError,
    InvalidResponseError,
    ProviderError,
    RateLimitExceededError,
)
from app.ai_advisory.evidence import DecisionEvidence
from app.ai_advisory.prompts import build_post_trade_prompt
from app.ai_advisory.providers.base import LLMProvider, LLMRequest
from app.ai_advisory.rate_limit import RateLimiterGroup
from app.ai_advisory.validator import parse_llm_json


@dataclass(frozen=True)
class PostTradeAnalysisResult:
    analysis_id: str
    original_decision_id: str
    # "VALID" | "REJECTED_INVALID_SCHEMA" | "PROVIDER_ERROR" | "BUDGET_EXCEEDED" | "RATE_LIMITED"
    status: str
    consistent_with_evidence: str | None = None
    misleading_evidence: tuple[str, ...] = ()
    missing_evidence: tuple[str, ...] = ()
    summary: str | None = None
    failure_reason: str | None = None
    estimated_cost_usd: float = 0.0
    timestamp: datetime | None = None


async def analyze_post_trade(
    *,
    provider: LLMProvider,
    model: str,
    budget: BudgetGuard,
    rate_limiter: RateLimiterGroup,
    original_evidence: DecisionEvidence,
    original_decision: LLMDecisionContext,
    outcome: DecisionOutcome,
    timeout_seconds: float = 20.0,
    max_output_tokens: int = 512,
    temperature: float = 0.1,
) -> PostTradeAnalysisResult:
    built = build_post_trade_prompt(
        original_evidence=original_evidence,
        original_decision_summary={
            "action": original_decision.action.value,
            "status": original_decision.status.value,
            "reasoning_summary": (
                original_decision.decision.reasoning_summary if original_decision.decision else None
            ),
        },
        actual_outcome={
            "actual_direction": outcome.actual_direction,
            "return_after_horizon_pct": outcome.return_after_horizon_pct,
            "max_adverse_excursion_pct": outcome.max_adverse_excursion_pct,
            "max_favorable_excursion_pct": outcome.max_favorable_excursion_pct,
            "pnl_if_executed": outcome.pnl_if_executed,
            "was_executed": outcome.was_executed,
        },
    )

    try:
        rate_limiter.check()
    except RateLimitExceededError as exc:
        return _failure(original_decision.decision_id, "RATE_LIMITED", str(exc))

    pre_call = estimate_pre_call_cost(
        model=model,
        prompt_chars=len(built.system_prompt) + len(built.user_prompt),
        max_output_tokens=max_output_tokens,
    )
    try:
        budget.check_pre_call(pre_call.estimated_cost_usd)
    except BudgetExceededError as exc:
        return _failure(original_decision.decision_id, "BUDGET_EXCEEDED", str(exc))

    request = LLMRequest(
        model=model,
        system_prompt=built.system_prompt,
        user_prompt=built.user_prompt,
        json_schema=built.json_schema,
        schema_name=built.schema_name,
        max_output_tokens=max_output_tokens,
        temperature=temperature,
        timeout_seconds=timeout_seconds,
    )

    rate_limiter.concurrency.acquire()
    try:
        rate_limiter.record_call()
        response = await provider.complete(request)
    except ProviderError as exc:
        return _failure(original_decision.decision_id, "PROVIDER_ERROR", str(exc))
    finally:
        rate_limiter.concurrency.release()

    cost = estimate_cost(
        model=response.model,
        input_tokens=response.input_tokens,
        output_tokens=response.output_tokens,
    )
    try:
        payload = parse_llm_json(response.content)
        consistent = str(payload["consistent_with_evidence"])
        misleading_raw = payload["misleading_evidence"]
        missing_raw = payload["missing_evidence"]
        if not isinstance(misleading_raw, list) or not isinstance(missing_raw, list):
            raise InvalidResponseError("misleading_evidence/missing_evidence must be arrays")
        misleading = tuple(str(x) for x in misleading_raw)
        missing = tuple(str(x) for x in missing_raw)
        summary = str(payload["summary"])
        if consistent not in ("YES", "NO", "PARTIAL", "UNKNOWN"):
            raise InvalidResponseError(f"unexpected consistent_with_evidence value {consistent!r}")
    except (KeyError, InvalidResponseError, TypeError) as exc:
        budget.record_spend(cost.estimated_cost_usd)
        return _failure(
            original_decision.decision_id,
            "REJECTED_INVALID_SCHEMA",
            str(exc),
            cost.estimated_cost_usd,
        )

    budget.record_spend(cost.estimated_cost_usd)
    return PostTradeAnalysisResult(
        analysis_id=str(uuid.uuid4()),
        original_decision_id=original_decision.decision_id,
        status="VALID",
        consistent_with_evidence=consistent,
        misleading_evidence=misleading,
        missing_evidence=missing,
        summary=summary,
        estimated_cost_usd=cost.estimated_cost_usd,
        timestamp=original_evidence.timestamp,
    )


def _failure(
    original_decision_id: str, status: str, reason: str, cost_usd: float = 0.0
) -> PostTradeAnalysisResult:
    return PostTradeAnalysisResult(
        analysis_id=str(uuid.uuid4()),
        original_decision_id=original_decision_id,
        status=status,
        failure_reason=reason,
        estimated_cost_usd=cost_usd,
    )
