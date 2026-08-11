"""`gate_research_validation` (task spec §"Readiness Integration": "The
Research Lab must provide evidence to the Readiness Engine.") — a pure
function over `ForwardTestEvidence`, tested directly without a DB."""

from __future__ import annotations

import uuid

from app.db.models import Experiment, ForwardTestSession
from app.readiness.evidence_provider import ForwardTestEvidence
from app.readiness.gates import gate_research_validation
from app.readiness.models import GateStatus


def _session(strategy_ids: list[str]) -> ForwardTestSession:
    row = ForwardTestSession()
    row.id = uuid.uuid4()
    row.strategy_ids = strategy_ids
    return row


def _experiment(experiment_id: str = "exp-1") -> Experiment:
    row = Experiment()
    row.id = uuid.uuid4()
    row.experiment_id = experiment_id
    row.strategy_id = "trend-following"
    return row


class TestGateResearchValidation:
    def test_no_backing_experiment_is_insufficient_evidence(self):
        evidence = ForwardTestEvidence(
            session=_session(["trend-following"]), research_experiments=[]
        )
        result = gate_research_validation(evidence)
        assert result.status is GateStatus.INSUFFICIENT_EVIDENCE
        assert result.gate_id == "research_validation"

    def test_backing_experiment_with_no_critical_warnings_passes(self):
        evidence = ForwardTestEvidence(
            session=_session(["trend-following"]),
            research_experiments=[_experiment()],
            research_critical_warning_count=0,
        )
        result = gate_research_validation(evidence)
        assert result.status is GateStatus.PASS

    def test_backing_experiment_with_critical_warning_fails(self):
        evidence = ForwardTestEvidence(
            session=_session(["trend-following"]),
            research_experiments=[_experiment()],
            research_critical_warning_count=2,
        )
        result = gate_research_validation(evidence)
        assert result.status is GateStatus.FAIL
        assert result.detail["critical_warning_count"] == 2

    def test_never_fabricates_evidence_that_does_not_exist(self):
        # No experiments matched at all -> INSUFFICIENT_EVIDENCE, never a
        # default PASS (task spec "Do NOT default missing evidence to
        # PASS").
        evidence = ForwardTestEvidence(session=_session([]), research_experiments=[])
        result = gate_research_validation(evidence)
        assert result.status is GateStatus.INSUFFICIENT_EVIDENCE
        assert result.source == "forward_test_session"
        assert result.calculation_method
        assert result.configuration_version is not None
