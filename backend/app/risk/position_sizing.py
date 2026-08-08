"""Modular position-sizing engine (RISK_ENGINE.md/task 'Position Sizing').

Each function below computes one candidate quantity from a single sizing
method. `select_position_size` runs every applicable method plus every hard
cap (capital, notional, liquidity, exposure) and returns the *minimum*
(safest) positive candidate -- "the system must select the safest valid
size," never the largest.

All functions are pure and side-effect free; nothing here touches the
capital ledger or reserves anything (that is `app/risk/pipeline.py`'s job,
after a size has been chosen).
"""

from __future__ import annotations

from dataclasses import dataclass

from app.domain.risk import SizingMethod

_EPSILON = 1e-9


def fixed_capital(capital: float, price: float) -> float:
    if price <= 0 or capital <= 0:
        return 0.0
    return capital / price


def fixed_percentage(available_capital: float, pct: float, price: float) -> float:
    if price <= 0 or available_capital <= 0 or pct <= 0:
        return 0.0
    return (available_capital * pct) / price


def risk_per_trade(capital: float, risk_pct: float, entry_price: float, stop_price: float) -> float:
    """Maximum quantity such that a stop-loss hit loses no more than
    `risk_pct` of `capital`. Example (RISK_ENGINE.md): capital=100_000,
    risk_pct=0.01, entry=100, stop=95 -> risk/unit=5 -> qty=200."""
    if capital <= 0 or risk_pct <= 0:
        return 0.0
    risk_per_unit = abs(entry_price - stop_price)
    if risk_per_unit <= _EPSILON:
        return 0.0
    max_loss = capital * risk_pct
    return max_loss / risk_per_unit


def atr_based(
    capital: float,
    risk_pct: float,
    *,
    atr: float | None,
    atr_multiplier: float,
) -> float:
    """Risk-per-trade sizing using an ATR-derived stop distance instead of an
    explicit stop price -- `atr` must be computed only from information
    available at decision time (no look-ahead), same contract as the
    Strategy Engine's indicator library."""
    if capital <= 0 or risk_pct <= 0 or atr is None or atr <= 0 or atr_multiplier <= 0:
        return 0.0
    stop_distance = atr * atr_multiplier
    if stop_distance <= _EPSILON:
        return 0.0
    return (capital * risk_pct) / stop_distance


def volatility_adjusted(
    base_quantity: float, *, atr_pct: float | None, target_atr_pct: float
) -> float:
    """Scales `base_quantity` inversely to volatility: higher ATR% than the
    target shrinks size, lower ATR% allows up to the unscaled base (never
    scaled *up* beyond it -- volatility adjustment only ever tightens)."""
    if base_quantity <= 0:
        return 0.0
    if atr_pct is None or atr_pct <= 0 or target_atr_pct <= 0:
        return base_quantity
    scale = min(1.0, target_atr_pct / atr_pct)
    return base_quantity * scale


def confidence_adjusted(base_quantity: float, *, confidence: float, min_multiplier: float) -> float:
    """Scales size by signal confidence in [min_multiplier, 1.0] -- weak
    agreement shrinks size, but confidence alone never grants unlimited size
    (RISK_ENGINE.md 'Evidence-Based Risk': confidence=100% != unlimited
    position)."""
    if base_quantity <= 0:
        return 0.0
    confidence = max(0.0, min(1.0, confidence))
    multiplier = min_multiplier + (1.0 - min_multiplier) * confidence
    return base_quantity * multiplier


def liquidity_adjusted(
    quantity: float, *, recent_volume: float | None, max_pct_of_volume: float, price: float
) -> float:
    """Caps quantity to a configurable fraction of recent traded volume so
    an order cannot be large relative to available liquidity."""
    if quantity <= 0:
        return 0.0
    if recent_volume is None or recent_volume <= 0 or price <= 0:
        return quantity
    max_qty = recent_volume * max_pct_of_volume
    return min(quantity, max_qty)


@dataclass(frozen=True)
class SizingInputs:
    entry_price: float
    stop_loss: float | None
    available_capital: float
    max_per_trade_capital: float
    max_position_notional: float  # 0 == no explicit notional cap
    risk_per_trade_pct: float
    atr: float | None
    atr_multiplier: float
    volatility_target_atr_pct: float
    atr_pct: float | None
    confidence: float
    min_confidence_multiplier: float
    recent_volume: float | None
    max_pct_of_recent_volume: float
    remaining_exposure_capacity: float  # capital-equivalent room left under exposure caps


@dataclass(frozen=True)
class SizingResult:
    quantity: float
    method: SizingMethod | None
    candidates: dict[SizingMethod, float]


def select_position_size(inputs: SizingInputs) -> SizingResult:
    """Computes every applicable sizing method plus every hard cap and
    returns the minimum positive candidate -- "whichever constraint is most
    restrictive wins" (RISK_ENGINE.md 'Maximum Position Size')."""
    if inputs.entry_price <= 0:
        return SizingResult(quantity=0.0, method=None, candidates={})

    candidates: dict[SizingMethod, float] = {}

    candidates[SizingMethod.FIXED_CAPITAL] = fixed_capital(
        min(inputs.available_capital, inputs.max_per_trade_capital), inputs.entry_price
    )

    if inputs.stop_loss is not None:
        rpt = risk_per_trade(
            inputs.available_capital,
            inputs.risk_per_trade_pct,
            inputs.entry_price,
            inputs.stop_loss,
        )
        candidates[SizingMethod.RISK_PER_TRADE] = rpt

    if inputs.atr is not None:
        candidates[SizingMethod.ATR_BASED] = atr_based(
            inputs.available_capital,
            inputs.risk_per_trade_pct,
            atr=inputs.atr,
            atr_multiplier=inputs.atr_multiplier,
        )

    base_for_vol = candidates.get(
        SizingMethod.RISK_PER_TRADE, candidates[SizingMethod.FIXED_CAPITAL]
    )
    candidates[SizingMethod.VOLATILITY_ADJUSTED] = volatility_adjusted(
        base_for_vol, atr_pct=inputs.atr_pct, target_atr_pct=inputs.volatility_target_atr_pct
    )

    candidates[SizingMethod.CONFIDENCE_ADJUSTED] = confidence_adjusted(
        base_for_vol, confidence=inputs.confidence, min_multiplier=inputs.min_confidence_multiplier
    )

    liquidity_base = min(c for c in candidates.values()) if candidates else 0.0
    candidates[SizingMethod.LIQUIDITY_ADJUSTED] = liquidity_adjusted(
        liquidity_base,
        recent_volume=inputs.recent_volume,
        max_pct_of_volume=inputs.max_pct_of_recent_volume,
        price=inputs.entry_price,
    )

    # Hard caps, expressed as additional (method-less) candidates.
    hard_caps: list[float] = []
    if inputs.max_position_notional > 0:
        hard_caps.append(inputs.max_position_notional / inputs.entry_price)
    if inputs.remaining_exposure_capacity >= 0:
        hard_caps.append(inputs.remaining_exposure_capacity / inputs.entry_price)

    all_values = list(candidates.values()) + hard_caps
    if not all_values:
        return SizingResult(quantity=0.0, method=None, candidates=candidates)

    chosen_qty = max(0.0, min(all_values))
    chosen_method: SizingMethod | None = None
    if chosen_qty > 0:
        for method, value in candidates.items():
            if abs(value - chosen_qty) <= _EPSILON:
                chosen_method = method
                break
    return SizingResult(quantity=chosen_qty, method=chosen_method, candidates=candidates)
