"""Stop-loss, take-profit, and trailing-stop simulation (task spec
§"Stop Loss", §"Take Profit", §"Trailing Stop").

Spot-only, long-only position model throughout (ARCHITECTURE.md/DATABASE.md:
"SPOT ONLY" for this phase — no margin/short support). All evaluation
functions here are pure and take only the data explicitly passed in — no
look-ahead is possible by construction as long as callers (the replay/demo
engine) only ever pass the current bar/tick, never a future one.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from app.domain.market import Candle
from app.domain.trading import OrderSide, TrailingStopConfig


class StopBasis(str, Enum):
    FIXED_PRICE = "fixed_price"
    FIXED_PERCENT = "fixed_percent"
    ATR = "atr"


class TakeProfitBasis(str, Enum):
    FIXED_PRICE = "fixed_price"
    FIXED_PERCENT = "fixed_percent"
    RISK_REWARD = "risk_reward"


@dataclass(frozen=True)
class StopLossSpec:
    basis: StopBasis
    percent: Decimal | None = None  # for FIXED_PERCENT, e.g. Decimal("2") == 2%
    price: Decimal | None = None  # for FIXED_PRICE
    atr_multiplier: Decimal | None = None  # for ATR
    atr_period: int = 14


@dataclass(frozen=True)
class TakeProfitSpec:
    basis: TakeProfitBasis
    percent: Decimal | None = None
    price: Decimal | None = None
    reward_ratio: Decimal | None = None  # for RISK_REWARD, e.g. Decimal("2") == 2R
    close_fraction: Decimal = Decimal(1)  # supports multiple-target architecture


def compute_atr(candles: list[Candle], period: int) -> Decimal | None:
    """Simple-moving-average True Range (a documented simplification of
    Wilder's smoothed ATR — adequate for stop-distance sizing at this
    phase). `candles` must already be windowed to "now or earlier" by the
    caller — the last `period + 1` entries are used (one extra for the
    first bar's previous-close)."""
    if len(candles) < period + 1:
        return None
    window = candles[-(period + 1) :]
    true_ranges: list[Decimal] = []
    for i in range(1, len(window)):
        bar = window[i]
        prev_close = window[i - 1].close
        tr = max(
            bar.high - bar.low,
            abs(bar.high - prev_close),
            abs(bar.low - prev_close),
        )
        true_ranges.append(tr)
    if not true_ranges:
        return None
    return sum(true_ranges, Decimal(0)) / Decimal(len(true_ranges))


def resolve_stop_loss_price(
    entry_price: Decimal, side: OrderSide, spec: StopLossSpec, *, atr_value: Decimal | None = None
) -> Decimal:
    if spec.basis == StopBasis.FIXED_PRICE:
        if spec.price is None:
            raise ValueError("FIXED_PRICE stop requires `price`")
        return spec.price
    if spec.basis == StopBasis.FIXED_PERCENT:
        if spec.percent is None:
            raise ValueError("FIXED_PERCENT stop requires `percent`")
        offset = entry_price * (spec.percent / Decimal(100))
        return entry_price - offset if side == OrderSide.BUY else entry_price + offset
    if spec.basis == StopBasis.ATR:
        if spec.atr_multiplier is None:
            raise ValueError("ATR stop requires `atr_multiplier`")
        if atr_value is None:
            raise ValueError(
                "ATR stop requires a computed `atr_value` (insufficient warm-up data?)"
            )
        offset = atr_value * spec.atr_multiplier
        return entry_price - offset if side == OrderSide.BUY else entry_price + offset
    raise ValueError(f"unknown stop basis: {spec.basis}")


def resolve_take_profit_price(
    entry_price: Decimal,
    side: OrderSide,
    spec: TakeProfitSpec,
    *,
    stop_price: Decimal | None = None,
) -> Decimal:
    if spec.basis == TakeProfitBasis.FIXED_PRICE:
        if spec.price is None:
            raise ValueError("FIXED_PRICE take-profit requires `price`")
        return spec.price
    if spec.basis == TakeProfitBasis.FIXED_PERCENT:
        if spec.percent is None:
            raise ValueError("FIXED_PERCENT take-profit requires `percent`")
        offset = entry_price * (spec.percent / Decimal(100))
        return entry_price + offset if side == OrderSide.BUY else entry_price - offset
    if spec.basis == TakeProfitBasis.RISK_REWARD:
        if spec.reward_ratio is None or stop_price is None:
            raise ValueError(
                "RISK_REWARD take-profit requires `reward_ratio` and a known `stop_price`"
            )
        risk = abs(entry_price - stop_price)
        reward = risk * spec.reward_ratio
        return entry_price + reward if side == OrderSide.BUY else entry_price - reward
    raise ValueError(f"unknown take-profit basis: {spec.basis}")


def is_stop_loss_triggered(side: OrderSide, stop_price: Decimal, current_price: Decimal) -> bool:
    return current_price <= stop_price if side == OrderSide.BUY else current_price >= stop_price


def is_take_profit_triggered(
    side: OrderSide, target_price: Decimal, current_price: Decimal
) -> bool:
    return current_price >= target_price if side == OrderSide.BUY else current_price <= target_price


def is_stop_loss_triggered_by_bar(side: OrderSide, stop_price: Decimal, bar: Candle) -> bool:
    """Bar-driven evaluation using only this bar's low/high — a long stop is
    hit if the bar traded at/through the stop price at any point (task spec:
    "The stop should be evaluated using information that would actually have
    been available at that timestamp")."""
    return bar.low <= stop_price if side == OrderSide.BUY else bar.high >= stop_price


def is_take_profit_triggered_by_bar(side: OrderSide, target_price: Decimal, bar: Candle) -> bool:
    return bar.high >= target_price if side == OrderSide.BUY else bar.low <= target_price


# --- Trailing stop (task spec §"Trailing Stop") -----------------------------


@dataclass
class TrailingStopState:
    """Mutable tracker — `update()` is the only way the stop level moves,
    and it never moves backward (against the position)."""

    side: OrderSide
    trail_percent: Decimal | None
    trail_amount: Decimal | None
    high_water_mark: Decimal
    current_stop_price: Decimal

    def __post_init__(self) -> None:
        if (self.trail_percent is None) == (self.trail_amount is None):
            raise ValueError("exactly one of trail_percent or trail_amount must be set")

    @classmethod
    def initialize(
        cls,
        side: OrderSide,
        entry_price: Decimal,
        *,
        trail_percent: Decimal | None = None,
        trail_amount: Decimal | None = None,
    ) -> TrailingStopState:
        state = cls(
            side=side,
            trail_percent=trail_percent,
            trail_amount=trail_amount,
            high_water_mark=entry_price,
            current_stop_price=entry_price,
        )
        state.current_stop_price = state._stop_from(entry_price)
        return state

    def _offset(self, reference_price: Decimal) -> Decimal:
        if self.trail_percent is not None:
            return reference_price * (self.trail_percent / Decimal(100))
        assert self.trail_amount is not None
        return self.trail_amount

    def _stop_from(self, reference_price: Decimal) -> Decimal:
        offset = self._offset(reference_price)
        return reference_price - offset if self.side == OrderSide.BUY else reference_price + offset

    def update(self, current_price: Decimal) -> Decimal:
        """Advance the high-water-mark (favorable direction only) and
        recompute the stop; the stop itself is then clamped so it can never
        move backward even if the offset calculation would otherwise imply
        it (e.g. a shrinking `trail_percent` reconfiguration)."""
        favorable = (
            current_price > self.high_water_mark
            if self.side == OrderSide.BUY
            else current_price < self.high_water_mark
        )
        if favorable:
            self.high_water_mark = current_price
            candidate_stop = self._stop_from(self.high_water_mark)
            if self.side == OrderSide.BUY:
                self.current_stop_price = max(self.current_stop_price, candidate_stop)
            else:
                self.current_stop_price = min(self.current_stop_price, candidate_stop)
        return self.current_stop_price

    def is_triggered(self, current_price: Decimal) -> bool:
        return is_stop_loss_triggered(self.side, self.current_stop_price, current_price)


def advance_trailing_stop(
    config: TrailingStopConfig, current_price: Decimal, side: OrderSide
) -> TrailingStopConfig:
    """Pure-functional equivalent of `TrailingStopState.update`, operating on
    (and returning a new) immutable `TrailingStopConfig` — used by
    `app/execution/demo_engine.py` so `Order.trailing_stop` can stay a frozen
    value object like every other order field."""
    state = TrailingStopState(
        side=side,
        trail_percent=config.trail_percent,
        trail_amount=config.trail_amount,
        high_water_mark=config.high_water_mark,
        current_stop_price=config.current_stop_price,
    )
    state.update(current_price)
    return TrailingStopConfig(
        trail_percent=state.trail_percent,
        trail_amount=state.trail_amount,
        high_water_mark=state.high_water_mark,
        current_stop_price=state.current_stop_price,
    )
