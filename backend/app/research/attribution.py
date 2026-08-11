"""Component attribution (task spec §"Component Attribution"). Diffs
adjacent variants in the ablation ladder to attribute return/risk changes to
the specific component each variant adds. **This is attribution, not causal
proof** (task spec: "Clearly label it") — a diff between two backtests run
over the same historical window is suggestive, not a controlled experiment;
`warnings_engine.py` separately flags when a sample is too small to trust
any of these numbers."""

from __future__ import annotations

from dataclasses import dataclass

from app.research.ablation import AblationResult, VariantResult
from app.research.config import ExperimentVariant

# Each entry: (component name, variant that adds it, variant it's compared against).
_ATTRIBUTION_EDGES: tuple[tuple[str, ExperimentVariant, ExperimentVariant], ...] = (
    ("strategy", ExperimentVariant.B_STRATEGY, ExperimentVariant.A_BASELINE),
    ("forecast", ExperimentVariant.C_STRATEGY_FORECAST, ExperimentVariant.B_STRATEGY),
    ("llm", ExperimentVariant.D_STRATEGY_LLM, ExperimentVariant.B_STRATEGY),
    ("forecast_and_llm", ExperimentVariant.E_STRATEGY_FORECAST_LLM, ExperimentVariant.B_STRATEGY),
    (
        "risk_engine",
        ExperimentVariant.F_FULL_RISK_CONTROLLED,
        ExperimentVariant.E_STRATEGY_FORECAST_LLM,
    ),
)


@dataclass
class ComponentContribution:
    component: str
    from_variant: ExperimentVariant
    to_variant: ExperimentVariant
    return_pct_delta: float | None
    sharpe_delta: float | None
    max_drawdown_pct_delta: float | None
    trade_count_delta: int | None
    is_attribution_not_causal_proof: bool = True
    # Task spec §"Cost Analysis": additional estimated LLM spend `to_variant`
    # incurred over `from_variant` — `None` when neither variant consults
    # the LLM (this edge doesn't apply), `0.0` when both/neither actually
    # called the (offline, free-by-default) provider.
    llm_cost_usd_delta: float | None = None

    def summary(self) -> str:
        if self.return_pct_delta is None:
            return f"{self.component}: insufficient data in one or both variants to attribute"
        sign = "+" if self.return_pct_delta >= 0 else ""
        base = f"{self.component}: {sign}{self.return_pct_delta:.2f}pp return"
        if self.sharpe_delta is not None:
            return f"{base}, Sharpe {self.sharpe_delta:+.3f}"
        return f"{base} (Sharpe unavailable)"


def _delta(a: VariantResult | None, b: VariantResult | None, metric_name: str) -> float | None:
    if a is None or b is None:
        return None
    a_val = getattr(a.metrics.core, metric_name, None)
    b_val = getattr(b.metrics.core, metric_name, None)
    if a_val is None or b_val is None:
        return None
    return float(a_val) - float(b_val)


def compute_component_attribution(ablation: AblationResult) -> list[ComponentContribution]:
    contributions: list[ComponentContribution] = []
    for component, to_variant, from_variant in _ATTRIBUTION_EDGES:
        to_result = ablation.get(to_variant)
        from_result = ablation.get(from_variant)
        if to_result is None or from_result is None:
            continue  # this experiment didn't enable both variants — nothing to attribute
        trade_delta = (
            to_result.num_trades - from_result.num_trades
            if to_result.num_trades is not None and from_result.num_trades is not None
            else None
        )
        cost_delta = (
            to_result.llm_cost_usd - from_result.llm_cost_usd
            if component in ("llm", "forecast_and_llm")
            else None
        )
        contributions.append(
            ComponentContribution(
                component=component,
                from_variant=from_variant,
                to_variant=to_variant,
                return_pct_delta=_delta(to_result, from_result, "total_return_pct"),
                sharpe_delta=_delta(to_result, from_result, "sharpe_ratio"),
                max_drawdown_pct_delta=_delta(to_result, from_result, "max_drawdown_pct"),
                trade_count_delta=trade_delta,
                llm_cost_usd_delta=cost_delta,
            )
        )
    return contributions
