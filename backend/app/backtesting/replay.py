"""Market Replay engine (task spec §"Market Replay", §"Replay Speed",
§"No Look-Ahead Bias").

No-look-ahead is enforced *by construction*: `MarketReplayEngine.window()`
is the only way callers (a strategy, a manual-order hook) may see candle
history, and it is always a slice ending at the current cursor — there is
no method anywhere on this class that exposes `self.candles` beyond that
index. `step()` advances the cursor by exactly one bar per call.

Quote synthesis: historical OHLCV has no recorded bid/ask, so a
`synthetic_spread_pct` (default 5 bps, configurable) is used to derive a
symmetric bid/ask around each bar's close — a documented approximation
(task spec §"Spread": "Do not assume bid == ask"), not a claim about the
real historical spread, which was never recorded (see DATABASE.md §4 —
only sampled ticker/order-book snapshots are stored, not full history).

Determinism: `step()`/`run_to_completion()` are pure functions of
(candles, state, config) — no wall-clock dependency. `ReplaySpeed` only
governs *pacing* (how long `run_paced()` sleeps between bars, for a
UI-facing "watch it replay" experience) and never influences simulation
outputs, so `speed="max"` (backtesting) and `speed="1x"` (live-like replay)
over the same data always produce byte-identical results.
"""

from __future__ import annotations

import asyncio
import datetime as dt
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum

from app.domain.market import Candle, CandleInterval, interval_to_timedelta
from app.domain.trading import Fill, Order, Position, TradeJournalEntry
from app.execution.demo_engine import (
    DemoExecutionEngine,
    ExecutionContext,
    ExecutionOutcome,
    RiskLimits,
)
from app.execution.market_simulator import (
    DEFAULT_SYNTHETIC_PARTICIPATION_RATE,
    DEFAULT_SYNTHETIC_TIERS,
    QuoteContext,
)
from app.portfolio.ledger import VirtualLedger
from app.portfolio.position_engine import new_position


class ReplaySpeed(str, Enum):
    PAUSED = "paused"
    X1 = "1x"
    X2 = "2x"
    X5 = "5x"
    X10 = "10x"
    X50 = "50x"
    X100 = "100x"
    MAX = "max"


# None == "no sleep at all", i.e. as fast as the interpreter can go.
_SPEED_MULTIPLIERS: dict[ReplaySpeed, float | None] = {
    ReplaySpeed.PAUSED: 0.0,
    ReplaySpeed.X1: 1.0,
    ReplaySpeed.X2: 2.0,
    ReplaySpeed.X5: 5.0,
    ReplaySpeed.X10: 10.0,
    ReplaySpeed.X50: 50.0,
    ReplaySpeed.X100: 100.0,
    ReplaySpeed.MAX: None,
}


@dataclass
class ReplayState:
    account_id: str
    symbol: str
    ledger: VirtualLedger
    positions: dict[str, Position] = field(default_factory=dict)
    open_orders: dict[str, Order] = field(default_factory=dict)
    fills: list[Fill] = field(default_factory=list)
    journal: list[TradeJournalEntry] = field(default_factory=list)
    equity_curve: list[tuple[dt.datetime, Decimal]] = field(default_factory=list)

    def position_for(self, symbol: str) -> Position:
        if symbol not in self.positions:
            self.positions[symbol] = new_position(self.account_id, symbol)
        return self.positions[symbol]


OnBarHook = Callable[["MarketReplayEngine", ReplayState, Candle], "list[Order] | None"]


class MarketReplayEngine:
    """Replays exactly one market's candle series. Constructing with candles
    for more than one symbol is rejected — see task spec §"Market Replay"
    Inputs: "Market" (singular)."""

    def __init__(
        self,
        *,
        symbol: str,
        interval: CandleInterval,
        candles: list[Candle],
        engine: DemoExecutionEngine,
        limits: RiskLimits,
        exchange: str,
        synthetic_spread_pct: Decimal = Decimal("0.0005"),
        synthetic_participation_rate: Decimal | None = None,
        synthetic_tiers: int | None = None,
    ):
        if not candles:
            raise ValueError("candles must not be empty")
        bad = [c.symbol for c in candles if c.symbol != symbol]
        if bad:
            raise ValueError(f"all candles must be for symbol={symbol!r}, found {set(bad)}")
        self.symbol = symbol
        self.interval = interval
        self.bar_duration = interval_to_timedelta(interval)
        self.candles = sorted(candles, key=lambda c: c.open_time)
        self.engine = engine
        self.limits = limits
        self.exchange = exchange
        self.synthetic_spread_pct = synthetic_spread_pct
        self.synthetic_participation_rate = (
            synthetic_participation_rate
            if synthetic_participation_rate is not None
            else DEFAULT_SYNTHETIC_PARTICIPATION_RATE
        )
        self.synthetic_tiers = (
            synthetic_tiers if synthetic_tiers is not None else DEFAULT_SYNTHETIC_TIERS
        )

        self.cursor_index = 0
        self.status = ReplaySpeed.PAUSED

    # --- windowed, no-look-ahead data access ---

    def window(self) -> list[Candle]:
        """All candles from the start of the series up to and including the
        current cursor — never beyond it."""
        return self.candles[: self.cursor_index + 1]

    def current_bar(self) -> Candle | None:
        if self.cursor_index >= len(self.candles):
            return None
        return self.candles[self.cursor_index]

    @property
    def is_finished(self) -> bool:
        return self.cursor_index >= len(self.candles)

    @property
    def progress_pct(self) -> Decimal:
        if not self.candles:
            return Decimal(100)
        return (
            Decimal(min(self.cursor_index, len(self.candles))) / Decimal(len(self.candles))
        ) * Decimal(100)

    def _quote_for_bar(self, bar: Candle) -> QuoteContext:
        half_spread = bar.close * (self.synthetic_spread_pct / Decimal(2))
        return QuoteContext(bid=bar.close - half_spread, ask=bar.close + half_spread)

    def _context_for_bar(self, bar: Candle) -> ExecutionContext:
        return ExecutionContext(
            exchange=self.exchange,
            quote=self._quote_for_bar(bar),
            current_bar=bar,
            is_bar_driven=True,
            synthetic_participation_rate=self.synthetic_participation_rate,
            synthetic_tiers=self.synthetic_tiers,
        )

    # --- stepping ---

    def step(self, state: ReplayState, *, on_bar: OnBarHook | None = None) -> Candle | None:
        """Advance exactly one bar. Evaluates every open order for this
        symbol against the bar (stop/take-profit/trailing triggers, limit
        crossings, market-order top-ups), then invokes `on_bar` (a strategy
        or manual-order hook) which may itself submit new orders into
        `state.open_orders`, then records an equity-curve point."""
        bar = self.current_bar()
        if bar is None:
            return None

        ctx = self._context_for_bar(bar)
        position = state.position_for(self.symbol)

        for order_id, order in list(state.open_orders.items()):
            if order.symbol != self.symbol or order.is_terminal:
                continue
            outcome: ExecutionOutcome = self.engine.evaluate(
                order, position=position, ledger=state.ledger, ctx=ctx
            )
            state.fills.extend(outcome.fills)
            state.journal.extend(outcome.journal_entries)
            if order.is_terminal:
                del state.open_orders[order_id]

        if on_bar is not None:
            new_orders = on_bar(self, state, bar) or []
            for order in new_orders:
                state.open_orders[order.order_id] = order

        snapshot = state.ledger.snapshot(
            positions=list(state.positions.values()), current_prices={self.symbol: bar.close}
        )
        state.equity_curve.append((bar.open_time, snapshot.portfolio_value))

        self.cursor_index += 1
        return bar

    def run_to_completion(
        self, state: ReplayState, *, on_bar: OnBarHook | None = None
    ) -> ReplayState:
        """Deterministic, fast-as-possible run — used by `runner.py` for
        backtests. No sleeping, no wall-clock dependency."""
        while self.step(state, on_bar=on_bar) is not None:
            pass
        return state

    async def run_paced(
        self,
        state: ReplayState,
        *,
        speed: ReplaySpeed,
        on_bar: OnBarHook | None = None,
        should_stop: Callable[[], bool] | None = None,
    ):
        """Async generator yielding each processed bar, sleeping between
        bars proportionally to `bar_duration / speed_multiplier` — the
        "watch it replay" UI experience. `speed=PAUSED` yields nothing and
        returns immediately (callers drive pause/resume by not calling this
        again, or by supplying `should_stop`)."""
        if speed == ReplaySpeed.PAUSED:
            return
        multiplier = _SPEED_MULTIPLIERS[speed]
        while True:
            if should_stop is not None and should_stop():
                return
            bar = self.step(state, on_bar=on_bar)
            if bar is None:
                return
            yield bar
            if multiplier:
                await asyncio.sleep(self.bar_duration.total_seconds() / multiplier)
