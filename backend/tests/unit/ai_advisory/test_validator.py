from __future__ import annotations

import json

import pytest

from app.ai_advisory.errors import InvalidResponseError
from app.ai_advisory.validator import parse_llm_json, validate_decision_payload
from tests.fixtures.sample_evidence import sample_evidence

_GOOD_PAYLOAD = {
    "action": "BUY",
    "analysis_confidence": 0.7,
    "expected_direction": "UP",
    "supporting_evidence": ["3/4 strategies bullish"],
    "contradicting_evidence": [],
    "market_regime_assessment": "trending up, ADX confirms",
    "forecast_assessment": "UNKNOWN",
    "strategy_assessment": "trend-following signals BUY with high confidence",
    "risk_observations": [],
    "recommended_entry_zone": [99.0, 101.0],
    "recommended_stop_zone": [95.0, 97.0],
    "recommended_take_profit_zone": [105.0, 108.0],
    "recommended_holding_period": "SHORT_HOURS",
    "reasoning_summary": "Strategy and regime agree on an uptrend.",
    "uncertainty": 0.3,
    "warnings": [],
    "data_quality": "GOOD",
}


def test_parse_llm_json_rejects_non_json() -> None:
    with pytest.raises(InvalidResponseError, match="not valid JSON"):
        parse_llm_json("not json at all")


def test_parse_llm_json_rejects_non_object_json() -> None:
    with pytest.raises(InvalidResponseError, match="must be an object"):
        parse_llm_json("[1, 2, 3]")


def test_validate_decision_payload_accepts_well_formed_response() -> None:
    evidence = sample_evidence(current_price=100.0)
    decision = validate_decision_payload(json.dumps(_GOOD_PAYLOAD), evidence=evidence)
    assert decision.action.value == "BUY"
    assert decision.recommended_entry_zone == (99.0, 101.0)


def test_validate_decision_payload_rejects_unknown_action_enum() -> None:
    payload = {**_GOOD_PAYLOAD, "action": "YOLO_BUY"}
    with pytest.raises(InvalidResponseError):
        validate_decision_payload(json.dumps(payload), evidence=sample_evidence())


def test_validate_decision_payload_rejects_out_of_range_confidence() -> None:
    payload = {**_GOOD_PAYLOAD, "analysis_confidence": 1.5}
    with pytest.raises(InvalidResponseError):
        validate_decision_payload(json.dumps(payload), evidence=sample_evidence())


def test_validate_decision_payload_rejects_nan() -> None:
    raw = json.dumps(_GOOD_PAYLOAD).replace(
        '"analysis_confidence": 0.7', '"analysis_confidence": NaN'
    )
    with pytest.raises(InvalidResponseError):
        validate_decision_payload(raw, evidence=sample_evidence())


def test_validate_decision_payload_rejects_infinity() -> None:
    raw = json.dumps(_GOOD_PAYLOAD).replace(
        '"recommended_entry_zone": [99.0, 101.0]', '"recommended_entry_zone": [99.0, Infinity]'
    )
    with pytest.raises(InvalidResponseError):
        validate_decision_payload(raw, evidence=sample_evidence())


def test_validate_decision_payload_rejects_negative_zone_price() -> None:
    payload = {**_GOOD_PAYLOAD, "recommended_entry_zone": [-5.0, 10.0]}
    with pytest.raises(InvalidResponseError, match="strictly positive"):
        validate_decision_payload(json.dumps(payload), evidence=sample_evidence())


def test_validate_decision_payload_rejects_zone_far_from_current_price() -> None:
    """Entry zone at 10x the current price should be rejected as nonsensical
    (e.g. wrong asset scale / hallucinated price)."""
    payload = {**_GOOD_PAYLOAD, "recommended_entry_zone": [990.0, 1010.0]}
    with pytest.raises(InvalidResponseError, match="sanity threshold"):
        validate_decision_payload(
            json.dumps(payload), evidence=sample_evidence(current_price=100.0)
        )


def test_validate_decision_payload_rejects_buy_stop_above_price() -> None:
    """A BUY's stop-loss must be below the current price — a stop above price
    is directionally nonsensical for a long."""
    payload = {**_GOOD_PAYLOAD, "action": "BUY", "recommended_stop_zone": [101.0, 103.0]}
    with pytest.raises(InvalidResponseError, match="must be entirely below"):
        validate_decision_payload(
            json.dumps(payload), evidence=sample_evidence(current_price=100.0)
        )


def test_validate_decision_payload_rejects_buy_target_below_price() -> None:
    payload = {**_GOOD_PAYLOAD, "action": "BUY", "recommended_take_profit_zone": [90.0, 95.0]}
    with pytest.raises(InvalidResponseError, match="must be entirely above"):
        validate_decision_payload(
            json.dumps(payload), evidence=sample_evidence(current_price=100.0)
        )


def test_validate_decision_payload_rejects_sell_stop_below_price() -> None:
    payload = {
        **_GOOD_PAYLOAD,
        "action": "SELL",
        "expected_direction": "DOWN",
        "recommended_stop_zone": [95.0, 97.0],
        "recommended_take_profit_zone": [85.0, 90.0],
    }
    with pytest.raises(InvalidResponseError, match="must be entirely above"):
        validate_decision_payload(
            json.dumps(payload), evidence=sample_evidence(current_price=100.0)
        )


def test_validate_decision_payload_rejects_extra_unknown_field() -> None:
    payload = {**_GOOD_PAYLOAD, "position_size_usd": 5000.0}
    with pytest.raises(InvalidResponseError):
        validate_decision_payload(json.dumps(payload), evidence=sample_evidence())


def test_validate_decision_payload_rejects_missing_required_field() -> None:
    payload = dict(_GOOD_PAYLOAD)
    del payload["reasoning_summary"]
    with pytest.raises(InvalidResponseError):
        validate_decision_payload(json.dumps(payload), evidence=sample_evidence())


def test_validate_decision_payload_accepts_hold_with_null_zones() -> None:
    payload = {
        **_GOOD_PAYLOAD,
        "action": "HOLD",
        "recommended_entry_zone": None,
        "recommended_stop_zone": None,
        "recommended_take_profit_zone": None,
    }
    decision = validate_decision_payload(json.dumps(payload), evidence=sample_evidence())
    assert decision.action.value == "HOLD"
