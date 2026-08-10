"""Monte Carlo analysis over a completed backtest's trade sequence (task
spec §"Monte Carlo"). Randomizes trade order (and, optionally, resamples
returns with replacement) to estimate a distribution of possible drawdown
paths and an approximate "risk of ruin" — **not treated as proof of future
performance** (task spec's explicit caveat), only as a robustness check on
how much the reported equity curve depended on the particular order trades
happened to occur in.

Uses the stdlib `random.Random` seeded from `ExperimentConfig.random_seed`
so results are reproducible (task spec §"Result Reproducibility")."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from decimal import Decimal

from app.domain.trading import TradeJournalEntry


@dataclass
class MonteCarloResult:
    num_simulations: int
    num_trades: int
    max_drawdown_pct_p50: Decimal | None = None
    max_drawdown_pct_p95: Decimal | None = None
    max_drawdown_pct_worst: Decimal | None = None
    final_return_pct_p5: Decimal | None = None
    final_return_pct_p50: Decimal | None = None
    final_return_pct_p95: Decimal | None = None
    risk_of_ruin_pct: Decimal | None = None  # % of simulated paths that hit -100% equity
    warnings: list[str] = field(default_factory=list)


def _simulate_path(trade_pnls: list[Decimal], initial_capital: Decimal) -> tuple[Decimal, Decimal]:
    """Replays one (possibly reordered/resampled) trade sequence and
    returns (max_drawdown_pct, final_return_pct)."""
    equity = initial_capital
    peak = initial_capital
    max_dd = Decimal(0)
    ruined = False
    for pnl in trade_pnls:
        equity += pnl
        if equity <= 0:
            ruined = True
            equity = Decimal(0)
        peak = max(peak, equity)
        if peak > 0:
            dd = ((peak - equity) / peak) * Decimal(100)
            max_dd = max(max_dd, dd)
        if ruined:
            break
    final_return_pct = (
        ((equity - initial_capital) / initial_capital) * Decimal(100)
        if initial_capital > 0
        else Decimal(0)
    )
    if ruined:
        max_dd = Decimal(100)
    return max_dd, final_return_pct


def run_monte_carlo(
    trades: list[TradeJournalEntry],
    *,
    initial_capital: Decimal,
    num_simulations: int = 1000,
    seed: int = 42,
    resample_with_replacement: bool = True,
    min_trades: int = 20,
) -> MonteCarloResult:
    result = MonteCarloResult(num_simulations=num_simulations, num_trades=len(trades))
    if len(trades) < min_trades:
        result.warnings.append(
            f"only {len(trades)} trade(s), below the recommended minimum of {min_trades} for "
            "Monte Carlo to be meaningful — results below are illustrative only"
        )
    if not trades:
        result.warnings.append("no trades — Monte Carlo unavailable")
        return result

    rng = random.Random(seed)
    pnls = [t.net_pnl for t in trades]

    max_dds: list[Decimal] = []
    final_returns: list[Decimal] = []
    ruin_count = 0

    for _ in range(num_simulations):
        if resample_with_replacement:
            path = [rng.choice(pnls) for _ in pnls]
        else:
            path = list(pnls)
            rng.shuffle(path)
        max_dd, final_return = _simulate_path(path, initial_capital)
        max_dds.append(max_dd)
        final_returns.append(final_return)
        if final_return <= Decimal(-100):
            ruin_count += 1

    max_dds.sort()
    final_returns.sort()

    def _pct(values: list[Decimal], pct: float) -> Decimal:
        idx = min(len(values) - 1, max(0, int(len(values) * pct)))
        return values[idx]

    result.max_drawdown_pct_p50 = _pct(max_dds, 0.50)
    result.max_drawdown_pct_p95 = _pct(max_dds, 0.95)
    result.max_drawdown_pct_worst = max_dds[-1]
    result.final_return_pct_p5 = _pct(final_returns, 0.05)
    result.final_return_pct_p50 = _pct(final_returns, 0.50)
    result.final_return_pct_p95 = _pct(final_returns, 0.95)
    result.risk_of_ruin_pct = (Decimal(ruin_count) / Decimal(num_simulations)) * Decimal(100)

    return result
