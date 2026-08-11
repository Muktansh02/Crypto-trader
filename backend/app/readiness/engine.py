"""`ReadinessEngine` — evaluates all gates for a forward-test session and
persists the results as `ReadinessEvidence` rows (append-only — a new
evaluation adds new rows; `db.forward_test_repository.latest_readiness_evidence`
is what callers read, one row per gate, most recent)."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import forward_test_repository as ft_repo
from app.readiness.evidence_provider import ForwardTestEvidenceProvider
from app.readiness.gates import (
    gate_cost,
    gate_drift,
    gate_execution_reliability,
    gate_forward_test,
    gate_model_health,
    gate_operational_reliability,
    gate_performance_stability,
    gate_recovery,
    gate_regime_coverage,
    gate_research_validation,
    gate_risk_violations,
    gate_sample_size,
)
from app.readiness.models import GateResult


class ReadinessEngine:
    def __init__(self, evidence_provider: ForwardTestEvidenceProvider | None = None) -> None:
        self._evidence_provider = evidence_provider or ForwardTestEvidenceProvider()

    async def evaluate(
        self,
        session: AsyncSession,
        *,
        session_id: uuid.UUID,
        minimum_sample_size: int = 20,
        persist: bool = True,
    ) -> list[GateResult]:
        evidence = await self._evidence_provider.collect(session, session_id=session_id)

        results: list[GateResult] = [
            gate_forward_test(evidence),
            gate_sample_size(evidence, minimum_sample_size=minimum_sample_size),
            gate_risk_violations(evidence),
            gate_operational_reliability(evidence),
            gate_recovery(evidence),
            gate_execution_reliability(evidence),
            gate_model_health(evidence),
            gate_drift(evidence),
            gate_performance_stability(evidence, minimum_sample_size=minimum_sample_size),
            gate_regime_coverage(evidence),
            gate_cost(evidence),
            gate_research_validation(evidence),
        ]

        if persist:
            for result in results:
                await ft_repo.upsert_readiness_evidence(
                    session,
                    subject_type="forward_test_session",
                    subject_id=session_id,
                    gate_id=result.gate_id,
                    status=result.status.value,
                    source=result.source,
                    source_id=result.source_id,
                    configuration_version=result.configuration_version,
                    calculation_method=result.calculation_method,
                    detail=result.detail,
                )
            await session.commit()

        return results
