"""Strategy registry: enable/disable/lookup strategy classes by ID.

This is what lets the ensemble and API layers work against "whatever
strategies are configured" without hard-coding a strategy list, per
CLAUDE.md's core design principle ("strategies can be enabled, disabled,
configured ... without changing the core trading engine").
"""

from __future__ import annotations

from app.strategies.base import IStrategy


class StrategyRegistry:
    def __init__(self) -> None:
        self._classes: dict[str, type[IStrategy]] = {}
        self._enabled: set[str] = set()

    def register(self, strategy_cls: type[IStrategy], *, enabled: bool = True) -> None:
        # `strategy_id` is an abstract instance property; registration needs a
        # class-level identifier, so concrete strategies also expose STRATEGY_ID.
        strategy_id = getattr(strategy_cls, "STRATEGY_ID", None)
        if not strategy_id:
            raise ValueError(f"{strategy_cls.__name__} must define STRATEGY_ID")
        self._classes[strategy_id] = strategy_cls
        if enabled:
            self._enabled.add(strategy_id)

    def get(self, strategy_id: str) -> type[IStrategy]:
        if strategy_id not in self._classes:
            raise KeyError(f"unknown strategy_id {strategy_id!r}")
        return self._classes[strategy_id]

    def is_enabled(self, strategy_id: str) -> bool:
        return strategy_id in self._enabled

    def enable(self, strategy_id: str) -> None:
        if strategy_id not in self._classes:
            raise KeyError(f"unknown strategy_id {strategy_id!r}")
        self._enabled.add(strategy_id)

    def disable(self, strategy_id: str) -> None:
        self._enabled.discard(strategy_id)

    def enabled_ids(self) -> list[str]:
        return sorted(self._enabled)

    def all_ids(self) -> list[str]:
        return sorted(self._classes)


_default_registry: StrategyRegistry | None = None


def default_registry() -> StrategyRegistry:
    """Lazily builds and returns the process-wide registry with all Phase 6
    reference strategies registered (enabled by default)."""
    global _default_registry
    if _default_registry is None:
        from app.strategies.breakout import BreakoutStrategy
        from app.strategies.dca import DCAStrategy
        from app.strategies.mean_reversion import MeanReversionStrategy
        from app.strategies.momentum import MomentumStrategy
        from app.strategies.trend_following import TrendFollowingStrategy

        registry = StrategyRegistry()
        for cls in (
            TrendFollowingStrategy,
            MomentumStrategy,
            MeanReversionStrategy,
            BreakoutStrategy,
            DCAStrategy,
        ):
            registry.register(cls)
        _default_registry = registry
    return _default_registry
