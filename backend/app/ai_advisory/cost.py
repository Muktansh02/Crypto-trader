"""Token/cost estimation.

Task requirement "COST TRACKING": track estimated input/output/total tokens
and cost per request, per provider, per model. Pricing is looked up from a
small, explicit table (USD per 1M tokens) rather than trusting the provider
response for cost (providers report token *counts*, not always cost) — the
table is deliberately conservative (rounds up to the nearest known tier) so
the budget guard (`budget.py`) never under-counts spend.

Prices are configuration, not load-bearing logic — see
`docs/llm-model-selection.md` for the sourcing/date of these figures and a
reminder to keep them current.
"""

from __future__ import annotations

from dataclasses import dataclass

#: USD per 1,000,000 tokens, (input, output). Unknown models fall back to
#: `_DEFAULT_PRICE_PER_MILLION`, a deliberately pessimistic estimate so an
#: unrecognized/new model never silently bypasses the budget guard.
_PRICE_PER_MILLION_USD: dict[str, tuple[float, float]] = {
    "anthropic/claude-haiku-4.5": (1.00, 5.00),
    "anthropic/claude-sonnet-5": (2.00, 10.00),
    "anthropic/claude-opus-5": (5.00, 25.00),
    "openai/gpt-5.1": (1.25, 10.00),
}
_DEFAULT_PRICE_PER_MILLION_USD: tuple[float, float] = (5.00, 25.00)


@dataclass(frozen=True)
class CostEstimate:
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost_usd: float
    model: str


def price_for_model(model: str) -> tuple[float, float]:
    return _PRICE_PER_MILLION_USD.get(model, _DEFAULT_PRICE_PER_MILLION_USD)


def estimate_cost(*, model: str, input_tokens: int, output_tokens: int) -> CostEstimate:
    input_price, output_price = price_for_model(model)
    cost = (input_tokens / 1_000_000) * input_price + (output_tokens / 1_000_000) * output_price
    return CostEstimate(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        estimated_cost_usd=round(cost, 6),
        model=model,
    )


def estimate_pre_call_cost(
    *, model: str, prompt_chars: int, max_output_tokens: int
) -> CostEstimate:
    """Pre-call, worst-case estimate used by the budget guard *before*
    spending money — assumes the maximum allowed output tokens are used.
    ~4 characters/token, consistent with the mock provider's estimator."""
    approx_input_tokens = max(1, prompt_chars // 4)
    return estimate_cost(
        model=model, input_tokens=approx_input_tokens, output_tokens=max_output_tokens
    )
