from __future__ import annotations

from decimal import Decimal

from app.backtesting.metrics import PerformanceMetrics
from app.research.metrics_ext import ExtendedMetrics
from app.research.ranking import rank_experiments


def em(**kwargs) -> ExtendedMetrics:
    return ExtendedMetrics(core=PerformanceMetrics(**kwargs))


class TestRanking:
    def test_higher_sortino_ranks_first_by_default(self):
        entries = [
            ("a", "A", em(sortino_ratio=Decimal("1.0"), total_return_pct=Decimal(50))),
            ("b", "B", em(sortino_ratio=Decimal("2.0"), total_return_pct=Decimal(10))),
        ]
        result = rank_experiments(entries)
        assert result.ranked[0].experiment_id == "b"
        assert result.ranked[0].rank == 1

    def test_never_ranks_solely_by_return(self):
        # b has a much higher return but a much worse (higher) drawdown and
        # no sortino data — a shouldn't lose to b just because b's return
        # is bigger, since sortino/drawdown come first in the default
        # criteria order.
        entries = [
            (
                "a",
                "A",
                em(
                    sortino_ratio=Decimal("1.5"),
                    max_drawdown_pct=Decimal(5),
                    total_return_pct=Decimal(5),
                ),
            ),
            (
                "b",
                "B",
                em(sortino_ratio=None, max_drawdown_pct=Decimal(80), total_return_pct=Decimal(500)),
            ),
        ]
        result = rank_experiments(entries)
        assert result.ranked[0].experiment_id == "a"

    def test_missing_metrics_sort_last_not_as_zero(self):
        entries = [
            ("a", "A", em(sortino_ratio=Decimal("-1.0"))),
            ("b", "B", em(sortino_ratio=None)),
        ]
        result = rank_experiments(entries)
        # a has a real (if negative) Sortino; b has none at all — a should
        # still rank ahead since "no data" is never treated as zero.
        assert result.ranked[0].experiment_id == "a"
