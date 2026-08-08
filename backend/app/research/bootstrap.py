"""Bootstrap confidence intervals on trade returns (task spec
§"Bootstrapping"). Distinct from `monte_carlo.py`'s full equity-path
simulation: this estimates uncertainty around a single summary statistic
(mean return per trade, win rate) via the standard percentile bootstrap,
using the stdlib `random.Random` seeded from `ExperimentConfig.random_seed`
for reproducibility."""

from __future__ import annotations

import random
import statistics
from dataclasses import dataclass, field

from app.domain.trading import TradeJournalEntry


@dataclass
class BootstrapInterval:
    statistic_name: str
    point_estimate: float
    ci_low: float
    ci_high: float
    confidence_level: float


@dataclass
class BootstrapResult:
    num_resamples: int
    num_trades: int
    mean_return: BootstrapInterval | None = None
    win_rate: BootstrapInterval | None = None
    warnings: list[str] = field(default_factory=list)


def _percentile_bootstrap(
    values: list[float],
    statistic,
    *,
    num_resamples: int,
    confidence_level: float,
    rng: random.Random,
) -> tuple[float, float, float]:
    point_estimate = statistic(values)
    resampled_stats = []
    n = len(values)
    for _ in range(num_resamples):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        resampled_stats.append(statistic(sample))
    resampled_stats.sort()
    alpha = (1 - confidence_level) / 2
    lo_idx = max(0, int(alpha * num_resamples))
    hi_idx = min(num_resamples - 1, int((1 - alpha) * num_resamples))
    return point_estimate, resampled_stats[lo_idx], resampled_stats[hi_idx]


def run_bootstrap(
    trades: list[TradeJournalEntry],
    *,
    num_resamples: int = 2000,
    confidence_level: float = 0.95,
    seed: int = 42,
    min_trades: int = 20,
) -> BootstrapResult:
    result = BootstrapResult(num_resamples=num_resamples, num_trades=len(trades))
    if len(trades) < min_trades:
        result.warnings.append(
            f"only {len(trades)} trade(s), below the recommended minimum of {min_trades} — "
            "confidence intervals below are illustrative only, not statistically reliable"
        )
    if not trades:
        result.warnings.append("no trades — bootstrap unavailable")
        return result

    rng = random.Random(seed)
    returns = [float(t.net_pnl) for t in trades]
    wins = [1.0 if t.net_pnl > 0 else 0.0 for t in trades]

    mean_point, mean_lo, mean_hi = _percentile_bootstrap(
        returns,
        statistics.mean,
        num_resamples=num_resamples,
        confidence_level=confidence_level,
        rng=rng,
    )
    result.mean_return = BootstrapInterval(
        statistic_name="mean_return_per_trade",
        point_estimate=mean_point,
        ci_low=mean_lo,
        ci_high=mean_hi,
        confidence_level=confidence_level,
    )

    win_point, win_lo, win_hi = _percentile_bootstrap(
        wins,
        statistics.mean,
        num_resamples=num_resamples,
        confidence_level=confidence_level,
        rng=rng,
    )
    result.win_rate = BootstrapInterval(
        statistic_name="win_rate",
        point_estimate=win_point,
        ci_low=win_lo,
        ci_high=win_hi,
        confidence_level=confidence_level,
    )

    return result
