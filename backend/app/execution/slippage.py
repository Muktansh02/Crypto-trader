"""Configurable slippage model (task spec §"Slippage").

`compute_slippage_pct` returns a *positive* fraction (e.g. `Decimal("0.001")`
== 0.1%) to apply against the reference price in the adverse direction —
buys execute at `reference_price * (1 + slippage_pct)`, sells at
`reference_price * (1 - slippage_pct)`. Callers decide the reference price
(mid, best bid/ask); this module only decides the magnitude.

When real order-book depth is used (`app/execution/market_simulator.py`
book-walk), the price impact of consuming multiple levels is *already*
realistic slippage — `OrderBookAwareSlippageModel` here contributes an
additional, typically small, fixed baseline on top (modeling effects a
static snapshot can't capture: latency between quote and fill, other
participants consuming the same book concurrently) rather than replacing the
book-walk's own price discovery.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


class SlippageModel(Protocol):
    def compute_slippage_pct(
        self,
        *,
        requested_quantity: Decimal,
        reference_price: Decimal,
        recent_volatility_pct: Decimal | None = None,
        typical_liquidity: Decimal | None = None,
    ) -> Decimal: ...


@dataclass(frozen=True)
class FixedPercentageSlippageModel:
    """Constant slippage regardless of size/volatility — the simplest,
    always-available fallback."""

    slippage_pct: Decimal = Decimal("0.0005")  # 5 bps default placeholder

    def compute_slippage_pct(self, **_kwargs) -> Decimal:
        return self.slippage_pct


@dataclass(frozen=True)
class VolatilityAdjustedSlippageModel:
    """Slippage scales with recent realized volatility — turbulent markets
    get wider assumed impact. `recent_volatility_pct` is expected to be a
    short-window (e.g. last N bars) high-low range as a percentage of price;
    callers compute it from candle data before calling."""

    base_pct: Decimal = Decimal("0.0003")
    volatility_multiplier: Decimal = Decimal("0.25")

    def compute_slippage_pct(
        self, *, recent_volatility_pct: Decimal | None = None, **_kwargs
    ) -> Decimal:
        vol = recent_volatility_pct or Decimal(0)
        return self.base_pct + (self.volatility_multiplier * vol)


@dataclass(frozen=True)
class SizeAdjustedSlippageModel:
    """Slippage scales with order size relative to typical available
    liquidity (e.g. average bar volume or top-of-book depth) — larger orders
    relative to the market move the price more."""

    base_pct: Decimal = Decimal("0.0002")
    size_impact_coefficient: Decimal = Decimal("0.5")

    def compute_slippage_pct(
        self,
        *,
        requested_quantity: Decimal,
        typical_liquidity: Decimal | None = None,
        **_kwargs,
    ) -> Decimal:
        if not typical_liquidity or typical_liquidity <= 0:
            return self.base_pct
        participation = requested_quantity / typical_liquidity
        return self.base_pct + (self.size_impact_coefficient * participation)


@dataclass(frozen=True)
class OrderBookAwareSlippageModel:
    """Small fixed baseline layered on top of a real order-book walk (see
    module docstring) — not a replacement for the walk's own price impact."""

    baseline_pct: Decimal = Decimal("0.0001")

    def compute_slippage_pct(self, **_kwargs) -> Decimal:
        return self.baseline_pct


def apply_slippage(reference_price: Decimal, slippage_pct: Decimal, *, is_buy: bool) -> Decimal:
    if slippage_pct < 0:
        raise ValueError("slippage_pct must be non-negative")
    factor = Decimal(1) + slippage_pct if is_buy else Decimal(1) - slippage_pct
    return reference_price * factor
