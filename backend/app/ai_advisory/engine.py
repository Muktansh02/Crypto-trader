"""`LLMIntelligenceEngine` — orchestrates evidence -> cache -> budget/rate
limits -> prompt -> provider -> validation -> audit trail.

This is the single call site the rest of the system (and, later, the
Decision Pipeline) uses. It NEVER raises for an expected failure mode
(provider timeout/unavailable, invalid JSON, rate limit, budget exceeded) —
per `ARCHITECTURE.md` §1 principle 5 ("fail safe, not fail open") and the
task's "FAILURE MODE" requirement, every call returns an `LLMDecisionContext`
with a `DecisionStatus` describing exactly what happened, always safe to
read via `.action` (which falls back to `HOLD`). Only a genuine programming
error (e.g. a bug in this module) propagates as an exception.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.ai_advisory.audit import AuditTrail
from app.ai_advisory.budget import BudgetGuard
from app.ai_advisory.cache import DecisionCache, cache_key
from app.ai_advisory.config import AnalysisMode, LLMAdvisoryConfig
from app.ai_advisory.cost import estimate_cost, estimate_pre_call_cost
from app.ai_advisory.decision import DecisionStatus, LLMDecisionContext, LLMRawDecision
from app.ai_advisory.errors import (
    BudgetExceededError,
    InvalidResponseError,
    ProviderError,
    RateLimitExceededError,
)
from app.ai_advisory.evidence import DecisionEvidence
from app.ai_advisory.providers.base import LLMProvider, LLMRequest
from app.ai_advisory.rate_limit import RateLimiterGroup
from app.ai_advisory.validator import validate_decision_payload

CONFIG_VERSION = "ai-advisory-config-v1"


@dataclass
class EngineDependencies:
    """Grouped, injectable dependencies — makes `LLMIntelligenceEngine`
    fully testable without any real network access or wall-clock sleep."""

    provider: LLMProvider
    config: LLMAdvisoryConfig
    cache: DecisionCache = field(default_factory=DecisionCache)
    audit: AuditTrail = field(default_factory=AuditTrail)
    budget: BudgetGuard | None = None
    rate_limiter: RateLimiterGroup | None = None

    def __post_init__(self) -> None:
        if self.budget is None:
            self.budget = BudgetGuard(
                daily_budget_usd=self.config.daily_budget_usd,
                monthly_budget_usd=self.config.monthly_budget_usd,
                max_cost_per_request_usd=self.config.max_cost_per_request_usd,
            )
        if self.rate_limiter is None:
            self.rate_limiter = RateLimiterGroup(
                max_per_minute=self.config.max_requests_per_minute,
                max_per_hour=self.config.max_requests_per_hour,
                max_concurrent=self.config.max_concurrent_requests,
            )


class LLMIntelligenceEngine:
    def __init__(self, deps: EngineDependencies) -> None:
        self._deps = deps

    @property
    def audit(self) -> AuditTrail:
        return self._deps.audit

    @property
    def budget(self) -> BudgetGuard:
        assert self._deps.budget is not None
        return self._deps.budget

    @property
    def cache(self) -> DecisionCache:
        return self._deps.cache

    @property
    def config(self) -> LLMAdvisoryConfig:
        return self._deps.config

    async def analyze(
        self, evidence: DecisionEvidence, *, mode: AnalysisMode
    ) -> LLMDecisionContext:
        from app.ai_advisory.prompts import build_decision_prompt

        config = self._deps.config

        if not config.enabled:
            return self._fallback(
                evidence, status=DecisionStatus.FALLBACK_NO_LLM, reason="LLM_ENABLED=false"
            )

        role = config.model_role_for_mode(mode)
        model = config.model_id_for_role(role)
        built = build_decision_prompt(evidence, mode=mode)

        key = cache_key(
            evidence=evidence,
            model=model,
            prompt_version=built.prompt_version,
            config_version=CONFIG_VERSION,
            bucket_seconds=config.cache_ttl_seconds,
        )
        cached = self._deps.cache.get(key)
        if cached is not None:
            return cached

        try:
            self._deps.rate_limiter.check()  # type: ignore[union-attr]
        except RateLimitExceededError as exc:
            return self._fallback(evidence, status=DecisionStatus.RATE_LIMITED, reason=str(exc))

        pre_call = estimate_pre_call_cost(
            model=model,
            prompt_chars=len(built.system_prompt) + len(built.user_prompt),
            max_output_tokens=config.max_output_tokens,
        )
        try:
            self._deps.budget.check_pre_call(pre_call.estimated_cost_usd)  # type: ignore[union-attr]
        except BudgetExceededError as exc:
            return self._fallback(evidence, status=DecisionStatus.BUDGET_EXCEEDED, reason=str(exc))

        request = LLMRequest(
            model=model,
            system_prompt=built.system_prompt,
            user_prompt=built.user_prompt,
            json_schema=built.json_schema,
            schema_name=built.schema_name,
            max_output_tokens=config.max_output_tokens,
            temperature=config.temperature,
            timeout_seconds=config.timeout_seconds,
        )

        self._deps.rate_limiter.concurrency.acquire()  # type: ignore[union-attr]
        try:
            self._deps.rate_limiter.record_call()  # type: ignore[union-attr]
            decision_ctx = await self._call_with_retry(
                request=request,
                evidence=evidence,
                model=model,
                prompt_version=built.prompt_version,
            )
        finally:
            self._deps.rate_limiter.concurrency.release()  # type: ignore[union-attr]

        self._deps.audit.record(decision_ctx)
        if decision_ctx.status is DecisionStatus.VALID:
            self._deps.cache.put(key, decision_ctx, ttl_seconds=config.cache_ttl_seconds)
        return decision_ctx

    async def _call_with_retry(
        self, *, request: LLMRequest, evidence: DecisionEvidence, model: str, prompt_version: str
    ) -> LLMDecisionContext:
        config = self._deps.config
        last_error: Exception | None = None
        attempts = max(1, config.max_retries + 1)
        for _attempt in range(attempts):
            started = time.monotonic()
            try:
                response = await self._deps.provider.complete(request)
            except ProviderError as exc:
                last_error = exc
                continue

            latency_ms = (time.monotonic() - started) * 1000
            cost = estimate_cost(
                model=response.model,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
            )
            try:
                decision = validate_decision_payload(response.content, evidence=evidence)
            except InvalidResponseError as exc:
                self._deps.budget.record_spend(cost.estimated_cost_usd)  # type: ignore[union-attr]
                return self._build_context(
                    evidence=evidence,
                    model=model,
                    prompt_version=prompt_version,
                    status=DecisionStatus.REJECTED_INVALID_SCHEMA,
                    failure_reason=str(exc),
                    decision=None,
                    cost=cost,
                    latency_ms=latency_ms,
                    provider=response.provider_name,
                )

            self._deps.budget.record_spend(cost.estimated_cost_usd)  # type: ignore[union-attr]
            return self._build_context(
                evidence=evidence,
                model=model,
                prompt_version=prompt_version,
                status=DecisionStatus.VALID,
                failure_reason=None,
                decision=decision,
                cost=cost,
                latency_ms=latency_ms,
                provider=response.provider_name,
            )

        return self._fallback(
            evidence,
            status=DecisionStatus.PROVIDER_ERROR,
            reason=str(last_error) if last_error else "unknown provider error",
            model=model,
            prompt_version=prompt_version,
            record=False,  # caller (`analyze`) records the returned context itself
        )

    def _build_context(
        self,
        *,
        evidence: DecisionEvidence,
        model: str,
        prompt_version: str,
        status: DecisionStatus,
        failure_reason: str | None,
        decision: LLMRawDecision | None,
        cost: object,
        latency_ms: float,
        provider: str,
    ) -> LLMDecisionContext:
        from app.ai_advisory.cost import CostEstimate

        assert isinstance(cost, CostEstimate)
        return LLMDecisionContext(
            market=evidence.market,
            timestamp=evidence.timestamp,
            evidence_id=evidence.evidence_id,
            evidence_version=evidence.evidence_version,
            prompt_version=prompt_version,
            model=model,
            model_version=model,
            config_version=CONFIG_VERSION,
            status=status,
            decision=decision,
            failure_reason=failure_reason,
            input_tokens=cost.input_tokens,
            output_tokens=cost.output_tokens,
            estimated_cost_usd=cost.estimated_cost_usd,
            latency_ms=latency_ms,
            provider=provider,
        )

    def _fallback(
        self,
        evidence: DecisionEvidence,
        *,
        status: DecisionStatus,
        reason: str,
        model: str = "none",
        prompt_version: str = "none",
        record: bool = True,
    ) -> LLMDecisionContext:
        """The mandatory "no LLM information -> deterministic layer stays
        operational" behavior: returns a HOLD-safe, non-VALID context. The
        caller (decision policy / API layer) must treat `.action` (always
        HOLD here) as "no LLM opinion available", not as an LLM-endorsed
        HOLD signal.

        `record=False` is used by `_call_with_retry`, whose own caller
        (`analyze`) records the returned context itself — avoiding a
        double-record against the append-only `AuditTrail`."""
        ctx = LLMDecisionContext(
            market=evidence.market,
            timestamp=evidence.timestamp,
            evidence_id=evidence.evidence_id,
            evidence_version=evidence.evidence_version,
            prompt_version=prompt_version,
            model=model,
            model_version=model,
            config_version=CONFIG_VERSION,
            status=status,
            decision=None,
            failure_reason=reason,
        )
        if record:
            self._deps.audit.record(ctx)
        return ctx
