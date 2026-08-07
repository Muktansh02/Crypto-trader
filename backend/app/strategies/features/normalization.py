"""Reusable feature normalization with leakage protection.

Rule (docs/strategy-engine.md "Feature Normalization"): normalization
statistics must be fit ONLY on data available at fit time, never on the full
dataset. A `RollingNormalizer` is fit once on a historical/training slice and
then applied (never refit) to later data — including backtest "future"
candles and live data — so no information from t+1..T leaks into features at
time t.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class Transformer(Protocol):
    """Fit/transform interface any normalization strategy can implement."""

    def fit(self, values: list[float]) -> Transformer: ...

    def transform(self, value: float) -> float: ...

    @property
    def is_fitted(self) -> bool: ...


@dataclass
class ZScoreNormalizer:
    """Standardizes using mean/std computed once from a fit() call.

    Deliberately has no `fit_transform` over the full series — callers must
    call `fit()` on a strictly historical slice (e.g. the backtest's training
    window) and then `transform()` one value at a time going forward. This
    shape makes "fit on the whole dataset" structurally awkward to do by
    accident.
    """

    mean: float = 0.0
    std: float = 1.0
    _fitted: bool = False

    def fit(self, values: list[float]) -> ZScoreNormalizer:
        if not values:
            raise ValueError("cannot fit normalizer on empty series")
        n = len(values)
        self.mean = sum(values) / n
        variance = sum((v - self.mean) ** 2 for v in values) / n
        self.std = variance**0.5 or 1.0
        self._fitted = True
        return self

    def transform(self, value: float) -> float:
        if not self._fitted:
            raise RuntimeError("normalizer must be fit() before transform()")
        return (value - self.mean) / self.std

    @property
    def is_fitted(self) -> bool:
        return self._fitted


@dataclass
class MinMaxNormalizer:
    """Scales to [0, 1] using min/max computed once from a fit() call."""

    min_value: float = 0.0
    max_value: float = 1.0
    _fitted: bool = False

    def fit(self, values: list[float]) -> MinMaxNormalizer:
        if not values:
            raise ValueError("cannot fit normalizer on empty series")
        self.min_value = min(values)
        self.max_value = max(values)
        self._fitted = True
        return self

    def transform(self, value: float) -> float:
        if not self._fitted:
            raise RuntimeError("normalizer must be fit() before transform()")
        span = self.max_value - self.min_value
        if span == 0:
            return 0.0
        return (value - self.min_value) / span

    @property
    def is_fitted(self) -> bool:
        return self._fitted
