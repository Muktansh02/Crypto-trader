"""JSON Schema for structured LLM output, matching `decision.py::LLMRawDecision`
field-for-field.

Written in the "strict" dialect most structured-output-capable providers
(including OpenRouter's `response_format: json_schema` with `strict: true`)
expect: every property listed in `required`, optional values expressed as a
nullable type rather than an absent key, and `additionalProperties: false`
everywhere — the task's "No unknown fields if strict schema is used" applies
at the schema level, not just in post-hoc validation.
"""

from __future__ import annotations

from typing import Any

_ACTIONS = ["BUY", "SELL", "HOLD", "CLOSE"]
_DIRECTIONS = ["UP", "DOWN", "SIDEWAYS", "UNKNOWN"]
_HOLDING_PERIODS = ["SCALP_MINUTES", "SHORT_HOURS", "MEDIUM_DAYS", "LONG_WEEKS_PLUS", "UNKNOWN"]
_DATA_QUALITY = ["GOOD", "DEGRADED", "STALE", "INSUFFICIENT"]

_ZONE_SCHEMA: dict[str, Any] = {
    "type": ["array", "null"],
    "items": {"type": "number"},
    "minItems": 2,
    "maxItems": 2,
}

_STRING_ARRAY: dict[str, Any] = {"type": "array", "items": {"type": "string"}}


def decision_analysis_json_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "action",
            "analysis_confidence",
            "expected_direction",
            "supporting_evidence",
            "contradicting_evidence",
            "market_regime_assessment",
            "forecast_assessment",
            "strategy_assessment",
            "risk_observations",
            "recommended_entry_zone",
            "recommended_stop_zone",
            "recommended_take_profit_zone",
            "recommended_holding_period",
            "reasoning_summary",
            "uncertainty",
            "warnings",
            "data_quality",
        ],
        "properties": {
            "action": {"type": "string", "enum": _ACTIONS},
            "analysis_confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "expected_direction": {"type": "string", "enum": _DIRECTIONS},
            "supporting_evidence": _STRING_ARRAY,
            "contradicting_evidence": _STRING_ARRAY,
            "market_regime_assessment": {"type": "string"},
            "forecast_assessment": {"type": "string"},
            "strategy_assessment": {"type": "string"},
            "risk_observations": _STRING_ARRAY,
            "recommended_entry_zone": _ZONE_SCHEMA,
            "recommended_stop_zone": _ZONE_SCHEMA,
            "recommended_take_profit_zone": _ZONE_SCHEMA,
            "recommended_holding_period": {"type": "string", "enum": _HOLDING_PERIODS},
            "reasoning_summary": {"type": "string", "maxLength": 1000},
            "uncertainty": {"type": "number", "minimum": 0, "maximum": 1},
            "warnings": _STRING_ARRAY,
            "data_quality": {"type": "string", "enum": _DATA_QUALITY},
        },
    }


def post_trade_analysis_json_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "consistent_with_evidence",
            "misleading_evidence",
            "missing_evidence",
            "summary",
        ],
        "properties": {
            "consistent_with_evidence": {
                "type": "string",
                "enum": ["YES", "NO", "PARTIAL", "UNKNOWN"],
            },
            "misleading_evidence": _STRING_ARRAY,
            "missing_evidence": _STRING_ARRAY,
            "summary": {"type": "string", "maxLength": 1000},
        },
    }


SCHEMA_REGISTRY: dict[str, Any] = {
    "decision-analysis-v1": decision_analysis_json_schema,
    "post-trade-analysis-v1": post_trade_analysis_json_schema,
}
