"""Market/limit order execution simulation (task spec §"Market Order
Simulation", §"Limit Order Simulation", §"Partial Fills", §"Spread").

Design summary (documented assumptions, per task spec's explicit requirement
to document every assumption):

1. **Reference quote.** Every simulation starts from a bid/ask (real ticker/
   order-book) or a candle's OHLC (historical replay/backtest). Mid price =
   `(bid + ask) / 2` when both are known.

2. **Liquidity source, in priority order:**
   - `OrderBookLiquidity` — a real `OrderBook` snapshot's bid/ask levels are
     walked directly. This is the most realistic path and is used whenever
     live/replay order-book data is available.
   - `SyntheticCandleLiquidity` — when no order-book data exists (the normal
     case for historical backtesting, since only OHLCV is stored, not L2
     depth), liquidity is *synthesized* from the candle's traded volume: a
     configurable `participation_rate` of the candle's volume is assumed
     available, spread across `num_tiers` price levels dispersed between the
     candle's close and its high (for buys) or low (for sells). This is a
     deliberately simple, clearly-labeled approximation — not a claim about
     actual historical order-book depth, which was never recorded.
   - **Full fallback** — if neither is available (e.g. only a last-trade
     price), the entire requested quantity is assumed to fill at the
     reference price, with the configured slippage model as the sole source
     of realistic price impact.

3. **Slippage is layered on top of whichever liquidity source was used.**
   The book/candle walk produces a "raw" volume-weighted average price
   (already realistic market-impact pricing when real depth is used); the
   configured `SlippageModel` (fees.py's sibling, slippage.py) is then
   applied multiplicatively against that raw price to model effects a
   static snapshot can't capture (latency, other concurrent participants).
   The delta between final and raw price, times filled quantity, is reported
   as `slippage_cost` — a distinct, auditable P&L line item.

4. **No look-ahead.** These functions are pure — they only ever see the
   book/candle/ticker data explicitly passed in by the caller. It is the
   caller's (execution engine's, replay engine's) responsibility to never
   pass data from "the future" relative to the simulated clock — see
   `app/backtesting/replay.py` for how that invariant is enforced.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.domain.market import Candle, OrderBook
from app.domain.trading import OrderSide
from app.execution.slippage import SlippageModel, apply_slippage

DEFAULT_SYNTHETIC_PARTICIPATION_RATE = Decimal("0.10")
DEFAULT_SYNTHETIC_TIERS = 5


@dataclass(frozen=True)
class LiquidityLevel:
    price: Decimal
    quantity: Decimal


@dataclass(frozen=True)
class FillLeg:
    price: Decimal
    quantity: Decimal


@dataclass(frozen=True)
class QuoteContext:
    """Spread/mid info captured at simulation time (task spec §"Spread":
    "Do not assume bid == ask")."""

    bid: Decimal | None
    ask: Decimal | None

    @property
    def mid(self) -> Decimal | None:
        if self.bid is not None and self.ask is not None:
            return (self.bid + self.ask) / Decimal(2)
        return self.bid or self.ask

    @property
    def spread(self) -> Decimal | None:
        if self.bid is not None and self.ask is not None:
            return self.ask - self.bid
        return None

    @property
    def spread_pct(self) -> Decimal | None:
        spread, mid = self.spread, self.mid
        if spread is None or not mid:
            return None
        return (spread / mid) * Decimal(100)

    def reference_price(self, side: OrderSide) -> Decimal:
        """The price a taker would pay/receive absent any depth/slippage
        modeling: ask for buys, bid for sells, falling back to mid/whichever
        side is known."""
        if side == OrderSide.BUY:
            price = self.ask or self.mid
        else:
            price = self.bid or self.mid
        if price is None:
            raise ValueError("no price information available (bid, ask, and mid all None)")
        return price


@dataclass(frozen=True)
class MarketFillResult:
    legs: list[FillLeg]
    filled_quantity: Decimal
    remaining_quantity: Decimal
    average_price: Decimal | None
    raw_average_price: Decimal | None  # before the slippage-model adjustment
    liquidity_source: str
    quote: QuoteContext
    slippage_cost: Decimal = Decimal(0)


def order_book_levels(book: OrderBook, side: OrderSide) -> list[LiquidityLevel]:
    """Asks (ascending price) for a buy walk, bids (descending price) for a
    sell walk — `OrderBook.asks`/`.bids` are already sorted that way by
    `OrderBookStateManager.current()`."""
    source = book.asks if side == OrderSide.BUY else book.bids
    return [
        LiquidityLevel(price=lvl.price, quantity=lvl.quantity) for lvl in source if lvl.quantity > 0
    ]


def synthetic_levels_from_candle(
    candle: Candle,
    side: OrderSide,
    *,
    participation_rate: Decimal = DEFAULT_SYNTHETIC_PARTICIPATION_RATE,
    num_tiers: int = DEFAULT_SYNTHETIC_TIERS,
) -> list[LiquidityLevel]:
    """Documented fallback liquidity model — see module docstring point 2."""
    if num_tiers < 1:
        raise ValueError("num_tiers must be >= 1")
    if participation_rate <= 0 or candle.volume <= 0:
        return []

    available_volume = candle.volume * participation_rate
    per_tier_qty = available_volume / Decimal(num_tiers)

    reference = candle.close
    extreme = candle.high if side == OrderSide.BUY else candle.low
    step = (extreme - reference) / Decimal(num_tiers) if num_tiers else Decimal(0)

    levels: list[LiquidityLevel] = []
    for tier in range(1, num_tiers + 1):
        price = reference + (step * Decimal(tier))
        if price <= 0:
            continue
        levels.append(LiquidityLevel(price=price, quantity=per_tier_qty))
    return levels


def walk_book(
    levels: list[LiquidityLevel], requested_quantity: Decimal
) -> tuple[list[FillLeg], Decimal]:
    """Consumes `levels` (assumed best-price-first) up to `requested_quantity`.
    Returns (legs, filled_quantity)."""
    legs: list[FillLeg] = []
    remaining = requested_quantity
    for level in levels:
        if remaining <= 0:
            break
        take = min(remaining, level.quantity)
        if take <= 0:
            continue
        legs.append(FillLeg(price=level.price, quantity=take))
        remaining -= take
    filled = requested_quantity - remaining
    return legs, filled


def volume_weighted_average_price(legs: list[FillLeg]) -> Decimal | None:
    total_qty = sum((leg.quantity for leg in legs), Decimal(0))
    if total_qty <= 0:
        return None
    notional = sum((leg.price * leg.quantity for leg in legs), Decimal(0))
    return notional / total_qty


_volume_weighted_average = volume_weighted_average_price


def simulate_market_order(
    *,
    side: OrderSide,
    requested_quantity: Decimal,
    quote: QuoteContext,
    levels: list[LiquidityLevel] | None,
    liquidity_source: str,
    slippage_model: SlippageModel,
    recent_volatility_pct: Decimal | None = None,
    typical_liquidity: Decimal | None = None,
) -> MarketFillResult:
    if requested_quantity <= 0:
        raise ValueError("requested_quantity must be positive")

    if levels:
        legs, filled = walk_book(levels, requested_quantity)
    else:
        # Full fallback: infinite liquidity at the reference price (module
        # docstring point 2) — the slippage model is the sole price-impact
        # source in this path.
        reference = quote.reference_price(side)
        legs = [FillLeg(price=reference, quantity=requested_quantity)]
        filled = requested_quantity
        liquidity_source = "fallback_reference_price"

    remaining = requested_quantity - filled
    raw_avg = _volume_weighted_average(legs)

    if raw_avg is None:
        return MarketFillResult(
            legs=[],
            filled_quantity=Decimal(0),
            remaining_quantity=requested_quantity,
            average_price=None,
            raw_average_price=None,
            liquidity_source=liquidity_source,
            quote=quote,
            slippage_cost=Decimal(0),
        )

    slippage_pct = slippage_model.compute_slippage_pct(
        requested_quantity=requested_quantity,
        reference_price=raw_avg,
        recent_volatility_pct=recent_volatility_pct,
        typical_liquidity=typical_liquidity,
    )
    final_avg = apply_slippage(raw_avg, slippage_pct, is_buy=(side == OrderSide.BUY))
    slippage_cost = abs(final_avg - raw_avg) * filled

    return MarketFillResult(
        legs=legs,
        filled_quantity=filled,
        remaining_quantity=remaining,
        average_price=final_avg,
        raw_average_price=raw_avg,
        liquidity_source=liquidity_source,
        quote=quote,
        slippage_cost=slippage_cost,
    )


# --- Limit order crossing (task spec §"Limit Order Simulation") -----------


def evaluate_limit_crossing_tick(
    *, side: OrderSide, limit_price: Decimal, quote: QuoteContext
) -> Decimal | None:
    """Live/replay tick-driven evaluation using a current bid/ask. Returns
    the fill price if the limit crosses the market, else None (order stays
    OPEN). Price improvement is modeled: a buy limit that crosses fills at
    the (better/lower) ask, not the limit price itself; symmetric for sells.
    """
    if side == OrderSide.BUY:
        if quote.ask is not None and quote.ask <= limit_price:
            return quote.ask
        return None
    else:
        if quote.bid is not None and quote.bid >= limit_price:
            return quote.bid
        return None


def evaluate_limit_crossing_bar(
    *, side: OrderSide, limit_price: Decimal, bar: Candle
) -> Decimal | None:
    """Bar-driven (backtest/replay) evaluation using only the *current* bar's
    OHLC — never a subsequent bar (no look-ahead, task spec §"Limit Order
    Simulation": "Historical simulation must never use future information").
    Since intrabar path is unknown from OHLC alone, a conservative
    no-price-improvement assumption is used: the order fills exactly at its
    limit price if the bar's range touched it, not at a possibly-better
    intrabar price."""
    if side == OrderSide.BUY:
        if bar.low <= limit_price:
            return limit_price
        return None
    else:
        if bar.high >= limit_price:
            return limit_price
        return None
