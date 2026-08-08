"""Validates raw provider output into a trusted `LLMRawDecision`.

Task requirements implemented here:
  - "STRUCTURED OUTPUT" / "LLM RESPONSE VALIDATION": parse strict JSON,
    validate against the schema/enums/numeric ranges; reject rather than
    guess on any failure.
  - "NUMERICAL SANITY": entry/stop/target zones are checked against the
    evidence's current price and the recommended action's direction;
    NaN/Infinity/negative-where-invalid values are rejected.
  - "NO ORDER GENERATION": this module never constructs anything
    order-shaped — its only output type is `LLMRawDecision`.

Nothing here ever falls back to a partially-parsed guess: any failure
raises `InvalidResponseError`, and the caller (`engine.py`) is responsible
for recording a `REJECTED_*` `LLMDecisionContext` rather than trading on it.
"""

from __future__ import annotations

import json
import math

from pydantic import ValidationError

from app.ai_advisory.decision import LLMRawDecision
from app.ai_advisory.errors import InvalidResponseError
from app.ai_advisory.evidence import DecisionEvidence
from app.domain.signal import SignalAction

#: How far a recommended zone may sit from the current price before it's
#: rejected as nonsensical (e.g. a fat-fingered/hallucinated price on a
#: different scale). 50% is deliberately generous — this is a sanity check,
#: not a trading rule; the Risk Engine applies real limits later.
_MAX_ZONE_DEVIATION_FRACTION = 0.5


def parse_llm_json(raw_content: str) -> dict[str, object]:
    """Strict JSON parse — no markdown-fence stripping, no "best effort"
    recovery. A model that wraps its JSON in prose or fences failed to follow
    the schema instruction and its response must be rejected, not repaired."""
    try:
        parsed = json.loads(raw_content)
    except json.JSONDecodeError as exc:
        raise InvalidResponseError(f"response was not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise InvalidResponseError("response JSON must be an object")
    return parsed


def _reject_non_finite(value: object, field_name: str) -> None:
    if (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and (math.isnan(value) or math.isinf(value))
    ):
        raise InvalidResponseError(f"{field_name} is NaN/Infinity — rejected")


def _check_finite_recursive(payload: object, path: str = "") -> None:
    if isinstance(payload, dict):
        for k, v in payload.items():
            _check_finite_recursive(v, f"{path}.{k}" if path else str(k))
    elif isinstance(payload, list):
        for i, v in enumerate(payload):
            _check_finite_recursive(v, f"{path}[{i}]")
    else:
        _reject_non_finite(payload, path)


def validate_decision_payload(raw_content: str, *, evidence: DecisionEvidence) -> LLMRawDecision:
    """Full pipeline: JSON parse -> finite-number check -> pydantic schema/enum
    validation -> numeric sanity against evidence. Raises `InvalidResponseError`
    on any failure."""
    payload = parse_llm_json(raw_content)
    _check_finite_recursive(payload)

    try:
        decision = LLMRawDecision.model_validate(payload)
    except ValidationError as exc:
        raise InvalidResponseError(f"schema/enum validation failed: {exc}") from exc

    _validate_numeric_sanity(decision, evidence)
    return decision


def _validate_numeric_sanity(decision: LLMRawDecision, evidence: DecisionEvidence) -> None:
    price = evidence.current_price

    for name, zone in (
        ("recommended_entry_zone", decision.recommended_entry_zone),
        ("recommended_stop_zone", decision.recommended_stop_zone),
        ("recommended_take_profit_zone", decision.recommended_take_profit_zone),
    ):
        if zone is None:
            continue
        low, high = zone
        if low <= 0 or high <= 0:
            raise InvalidResponseError(f"{name} must be strictly positive, got {zone}")
        for bound in (low, high):
            deviation = abs(bound - price) / price
            if deviation > _MAX_ZONE_DEVIATION_FRACTION:
                raise InvalidResponseError(
                    f"{name} bound {bound} deviates {deviation:.0%} from current "
                    f"price {price} — exceeds sanity threshold "
                    f"{_MAX_ZONE_DEVIATION_FRACTION:.0%}"
                )

    if decision.action is SignalAction.BUY:
        _validate_long_zone_directionality(decision, price)
    elif decision.action is SignalAction.SELL:
        _validate_short_zone_directionality(decision, price)


def _validate_long_zone_directionality(decision: LLMRawDecision, price: float) -> None:
    stop = decision.recommended_stop_zone
    target = decision.recommended_take_profit_zone
    if stop is not None and stop[1] >= price:
        raise InvalidResponseError(
            f"BUY recommended_stop_zone {stop} must be entirely below current price {price}"
        )
    if target is not None and target[0] <= price:
        raise InvalidResponseError(
            f"BUY recommended_take_profit_zone {target} must be entirely above "
            f"current price {price}"
        )


def _validate_short_zone_directionality(decision: LLMRawDecision, price: float) -> None:
    stop = decision.recommended_stop_zone
    target = decision.recommended_take_profit_zone
    if stop is not None and stop[0] <= price:
        raise InvalidResponseError(
            f"SELL recommended_stop_zone {stop} must be entirely above current price {price}"
        )
    if target is not None and target[1] >= price:
        raise InvalidResponseError(
            f"SELL recommended_take_profit_zone {target} must be entirely below "
            f"current price {price}"
        )
