from __future__ import annotations

import pytest

from app.ai_advisory.audit import AuditTrail, DecisionOutcome
from app.ai_advisory.decision import DecisionStatus, LLMDecisionContext
from tests.fixtures.sample_evidence import AS_OF, sample_evidence


def _ctx(market: str = "BTCINR") -> LLMDecisionContext:
    evidence = sample_evidence(market=market)
    return LLMDecisionContext(
        market=market,
        timestamp=evidence.timestamp,
        evidence_id=evidence.evidence_id,
        evidence_version=evidence.evidence_version,
        prompt_version="decision-analysis-v1",
        model="m",
        model_version="m",
        config_version="c1",
        status=DecisionStatus.FALLBACK_NO_LLM,
        decision=None,
        failure_reason="test",
    )


def test_record_and_get_round_trip() -> None:
    trail = AuditTrail()
    ctx = _ctx()
    trail.record(ctx)
    assert trail.get(ctx.decision_id) is ctx


def test_recording_same_decision_id_twice_is_rejected() -> None:
    """Append-only per SECURITY.md §7 — no silent overwrite."""
    trail = AuditTrail()
    ctx = _ctx()
    trail.record(ctx)
    with pytest.raises(ValueError, match="already recorded"):
        trail.record(ctx)


def test_list_filters_by_market_and_orders_newest_first() -> None:
    trail = AuditTrail()
    a = _ctx(market="BTCINR")
    b = _ctx(market="ETHINR")
    c = _ctx(market="BTCINR")
    trail.record(a)
    trail.record(b)
    trail.record(c)

    btc_only = trail.list(market="BTCINR")
    assert [d.decision_id for d in btc_only] == [c.decision_id, a.decision_id]


def test_list_respects_limit() -> None:
    trail = AuditTrail()
    for _ in range(5):
        trail.record(_ctx())
    assert len(trail.list(limit=2)) == 2


def test_eviction_bounds_memory() -> None:
    trail = AuditTrail(max_entries=2)
    ids = []
    for _ in range(3):
        ctx = _ctx()
        trail.record(ctx)
        ids.append(ctx.decision_id)
    assert len(trail) == 2
    assert trail.get(ids[0]) is None  # oldest evicted
    assert trail.get(ids[-1]) is not None


def test_record_outcome_requires_known_decision() -> None:
    trail = AuditTrail()
    outcome = DecisionOutcome(
        decision_id="unknown-id", market="BTCINR", timestamp=AS_OF, expected_direction="UP"
    )
    with pytest.raises(ValueError, match="unknown decision_id"):
        trail.record_outcome(outcome)


def test_record_and_get_outcome() -> None:
    trail = AuditTrail()
    ctx = _ctx()
    trail.record(ctx)
    outcome = DecisionOutcome(
        decision_id=ctx.decision_id,
        market=ctx.market,
        timestamp=AS_OF,
        expected_direction="UP",
        was_executed=False,
    )
    trail.record_outcome(outcome)
    stored = trail.get_outcome(ctx.decision_id)
    assert stored is not None
    assert stored.was_executed is False
