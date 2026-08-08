from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.ai_advisory.evidence import DataQualityStatus, DecisionEvidence, EvidenceFreshness
from tests.fixtures.sample_evidence import AS_OF, sample_evidence


def test_evidence_fingerprint_is_stable_for_identical_content() -> None:
    e1 = sample_evidence()
    e2 = sample_evidence()
    assert e1.fingerprint() == e2.fingerprint()


def test_evidence_fingerprint_changes_with_price() -> None:
    e1 = sample_evidence(current_price=100.0)
    e2 = sample_evidence(current_price=101.0)
    assert e1.fingerprint() != e2.fingerprint()


def test_evidence_fingerprint_ignores_evidence_id() -> None:
    e1 = sample_evidence()
    e2 = sample_evidence()
    assert e1.evidence_id != e2.evidence_id
    assert e1.fingerprint() == e2.fingerprint()


def test_future_freshness_timestamp_is_rejected() -> None:
    """Structural look-ahead guard, mirroring MarketDataWindow's own check.

    `model_copy(update=...)` does not re-run validators in pydantic v2, so
    this reconstructs via `model_validate` to actually exercise the guard.
    """
    data = sample_evidence().model_dump()
    data["price_freshness"]["timestamp"] = AS_OF + timedelta(hours=1)
    with pytest.raises(ValidationError, match="look-ahead"):
        DecisionEvidence.model_validate(data)


def test_stale_items_detects_stale_price() -> None:
    evidence = sample_evidence()
    stale_price_evidence = evidence.model_copy(
        update={
            "price_freshness": EvidenceFreshness(
                timestamp=AS_OF - timedelta(minutes=5), source="test", max_age_seconds=10.0
            )
        }
    )
    assert "current_price" in stale_price_evidence.stale_items()


def test_stale_items_empty_when_all_fresh() -> None:
    assert sample_evidence().stale_items() == []


def test_to_compact_dict_has_no_raw_candle_series() -> None:
    """Task requirement: never send raw historical datasets/full candle
    history to the LLM — only summaries."""
    compact = sample_evidence().to_compact_dict()
    serialized_keys = str(compact.keys())
    assert "candles" not in serialized_keys
    assert "orderbook" not in serialized_keys


def test_to_compact_dict_includes_age_seconds_for_freshness_transparency() -> None:
    compact = sample_evidence().to_compact_dict()
    assert "price_age_seconds" in compact
    assert "regime_age_seconds" in compact
    assert compact["strategy_signals"][0]["age_seconds"] >= 0


def test_data_quality_enum_values() -> None:
    assert {s.value for s in DataQualityStatus} == {"GOOD", "DEGRADED", "STALE", "INSUFFICIENT"}


def test_evidence_freshness_age_and_staleness() -> None:
    f = EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=30.0)
    assert f.age_seconds(AS_OF) == 0.0
    assert f.age_seconds(AS_OF + timedelta(seconds=45)) == 45.0
    assert f.is_stale(AS_OF + timedelta(seconds=45)) is True
    assert f.is_stale(AS_OF + timedelta(seconds=10)) is False


def test_evidence_rejects_non_positive_price() -> None:
    data = sample_evidence().model_dump()
    data["current_price"] = -1.0
    with pytest.raises(ValidationError):
        DecisionEvidence.model_validate(data)
