from __future__ import annotations

from app.ai_advisory.cost import estimate_cost, estimate_pre_call_cost, price_for_model


def test_estimate_cost_matches_known_price_table() -> None:
    estimate = estimate_cost(
        model="anthropic/claude-haiku-4.5", input_tokens=1_000_000, output_tokens=0
    )
    input_price, _ = price_for_model("anthropic/claude-haiku-4.5")
    assert estimate.estimated_cost_usd == input_price


def test_estimate_cost_unknown_model_uses_pessimistic_default() -> None:
    known = estimate_cost(model="anthropic/claude-haiku-4.5", input_tokens=1000, output_tokens=1000)
    unknown = estimate_cost(model="some/brand-new-model", input_tokens=1000, output_tokens=1000)
    assert unknown.estimated_cost_usd >= known.estimated_cost_usd


def test_estimate_cost_total_tokens_is_sum() -> None:
    estimate = estimate_cost(model="anthropic/claude-haiku-4.5", input_tokens=100, output_tokens=50)
    assert estimate.total_tokens == 150


def test_pre_call_cost_assumes_max_output_tokens() -> None:
    estimate = estimate_pre_call_cost(
        model="anthropic/claude-haiku-4.5", prompt_chars=400, max_output_tokens=1024
    )
    assert estimate.output_tokens == 1024
    assert estimate.input_tokens == 100  # 400 chars / 4
    assert estimate.estimated_cost_usd > 0
