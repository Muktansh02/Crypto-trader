"""Risk-adjusted ranking across experiments (task spec §"Risk-Adjusted
Ranking"/"Automatic Experiment Comparison"). Never ranks solely by return —
the ranking key is an explicit, ordered tuple of criteria, documented and
overridable, never a hidden formula."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.research.metrics_ext import ExtendedMetrics

# Default ranking (task spec's own example): primary out-of-sample Sortino,
# secondary max drawdown (lower is better), third profit factor, fourth
# return. Missing metrics sort last, never treated as zero (that would
# silently favor "no data" over "bad data").
DEFAULT_RANKING_CRITERIA: tuple[str, ...] = (
    "sortino_ratio",
    "max_drawdown_pct",
    "profit_factor",
    "total_return_pct",
)

# Whether each criterion should be maximized (True) or minimized (False).
_MAXIMIZE: dict[str, bool] = {
    "sortino_ratio": True,
    "sharpe_ratio": True,
    "calmar_ratio": True,
    "profit_factor": True,
    "total_return_pct": True,
    "win_rate": True,
    "max_drawdown_pct": False,
    "volatility_pct": False,
}


@dataclass
class RankedExperiment:
    experiment_id: str
    label: str
    metrics: ExtendedMetrics
    rank: int = 0


@dataclass
class RankingResult:
    criteria: tuple[str, ...]
    ranked: list[RankedExperiment] = field(default_factory=list)


def _sort_key(entry: RankedExperiment, criteria: tuple[str, ...]) -> tuple:
    key_parts = []
    for criterion in criteria:
        value = getattr(entry.metrics.core, criterion, None)
        maximize = _MAXIMIZE.get(criterion, True)
        # (has_value, comparable_value): missing values sort after present
        # ones regardless of direction — "no data" is never better OR worse
        # than a real number, it just can't compete.
        if value is None:
            key_parts.append((0, Decimal(0)))
        else:
            comparable = value if maximize else -value
            key_parts.append((1, comparable))
    return tuple(key_parts)


def rank_experiments(
    entries: list[tuple[str, str, ExtendedMetrics]],
    *,
    criteria: tuple[str, ...] = DEFAULT_RANKING_CRITERIA,
) -> RankingResult:
    """`entries`: list of (experiment_id, label, metrics). Ranking is
    transparent (task spec: "The ranking method must be transparent") — the
    exact criteria tuple used is carried on the result."""
    ranked_entries = [
        RankedExperiment(experiment_id=eid, label=label, metrics=m) for eid, label, m in entries
    ]
    ranked_entries.sort(key=lambda e: _sort_key(e, criteria), reverse=True)
    for i, entry in enumerate(ranked_entries, start=1):
        entry.rank = i
    return RankingResult(criteria=criteria, ranked=ranked_entries)
