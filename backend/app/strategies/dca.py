"""Strategy 5: DCA / Scheduled Entry.

A schedule-driven entry strategy: buy a fixed-size chunk every
`entry_interval_seconds`, up to `max_entries` times or until `max_capital`
is exhausted, then stop. This is architecture only — per CLAUDE.md's task
instructions ("Do not assume DCA is inherently profitable"), no claim is
made about expected return; `expected_return`/`risk_reward_ratio` are left
unset on every signal this strategy emits.

Internal schedule state (`entries_made`, `last_entry_at`) is bookkeeping the
strategy is allowed to keep about itself; it is advanced only via the
notification-only `on_order_update` hook (confirmed fills), never assumed
from a signal being emitted (a signal can be filtered/rejected downstream).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from app.domain.signal import MarketRegime, Signal, SignalAction, SignalStrength, hold_signal
from app.strategies.base import (
    IStrategy,
    OrderUpdateEvent,
    ParameterSpec,
    ParameterType,
    StrategyContext,
)
from app.strategies.features.pipeline import FeatureSet
from app.strategies.market_types import Timeframe


@dataclass
class DCAScheduleState:
    entries_made: int = 0
    capital_deployed: float = 0.0
    last_entry_at: datetime | None = None


class DCAStrategy(IStrategy):
    STRATEGY_ID = "dca"
    required_timeframes = (Timeframe.H1,)
    preferred_regimes: tuple[MarketRegime, ...] = ()  # regime-agnostic by design
    min_history_candles = 1

    @property
    def strategy_id(self) -> str:
        return self.STRATEGY_ID

    @property
    def strategy_version(self) -> str:
        return "v1"

    @classmethod
    def parameter_specs(cls) -> list[ParameterSpec]:
        return [
            ParameterSpec(
                "entry_interval_seconds",
                ParameterType.INT,
                24 * 3600,
                "Seconds between entries",
                60,
                30 * 24 * 3600,
            ),
            ParameterSpec(
                "max_entries", ParameterType.INT, 10, "Maximum number of scheduled entries", 1, 1000
            ),
            ParameterSpec(
                "capital_per_entry",
                ParameterType.FLOAT,
                100.0,
                "Notional per entry (informational, sizing owned by Risk Engine)",
                0.01,
                1_000_000,
            ),
            ParameterSpec(
                "max_capital",
                ParameterType.FLOAT,
                1000.0,
                "Total capital cap across all entries",
                0.01,
                100_000_000,
            ),
            ParameterSpec(
                "stop_loss_pct_from_avg_entry",
                ParameterType.FLOAT,
                25.0,
                "Halt schedule if price falls this %% below avg entry",
                0,
                100,
            ),
        ]

    def initialize(self) -> None:
        super().initialize()
        self.schedule_state = DCAScheduleState()

    def on_order_update(self, event: OrderUpdateEvent) -> None:
        if event.status == "FILLED" and event.average_fill_price is not None:
            self.schedule_state.entries_made += 1
            self.schedule_state.capital_deployed += event.filled_quantity * event.average_fill_price
            self.schedule_state.last_entry_at = event.timestamp

    def generate_signal(self, context: StrategyContext, features: FeatureSet) -> Signal:
        market, ts, tf = context.primary_market, context.as_of, self.required_timeframes[0]
        data_ts = features.candles[-1].close_time if features.candles else ts

        max_entries = self.config.get("max_entries", 10)
        capital_per_entry = self.config.get("capital_per_entry", 100.0)
        max_capital = self.config.get("max_capital", 1000.0)
        interval = timedelta(seconds=self.config.get("entry_interval_seconds", 24 * 3600))
        stop_loss_pct = self.config.get("stop_loss_pct_from_avg_entry", 25.0)

        state = getattr(self, "schedule_state", DCAScheduleState())

        if state.entries_made >= max_entries:
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason=f"schedule complete: {state.entries_made}/{max_entries} entries made",
                data_timestamp=data_ts,
            )
        if state.capital_deployed + capital_per_entry > max_capital:
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason=(
                    f"next entry would exceed max_capital "
                    f"({state.capital_deployed:.2f} + {capital_per_entry:.2f} > {max_capital:.2f})"
                ),
                data_timestamp=data_ts,
            )
        if state.last_entry_at is not None and ts - state.last_entry_at < interval:
            wait = interval - (ts - state.last_entry_at)
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason=f"cooldown: next entry due in {wait}",
                data_timestamp=data_ts,
            )
        if not context.position.can_buy():
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason="position not eligible for buy (pending order or fully allocated)",
                data_timestamp=data_ts,
            )

        avg_entry = context.position.average_entry_price
        close = features.close[-1] if features.close else None
        if avg_entry and close is not None:
            drawdown_pct = (avg_entry - close) / avg_entry * 100
            if drawdown_pct >= stop_loss_pct:
                return hold_signal(
                    timestamp=ts,
                    market=market,
                    timeframe=tf,
                    strategy_id=self.strategy_id,
                    strategy_version=self.strategy_version,
                    reason=(
                        f"schedule halted: price {drawdown_pct:.1f}%% below avg entry, "
                        f"stop condition {stop_loss_pct}%% reached"
                    ),
                    data_timestamp=data_ts,
                )

        if close is None:
            return hold_signal(
                timestamp=ts,
                market=market,
                timeframe=tf,
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                reason="NOT_READY: no market data available",
                data_timestamp=data_ts,
            )

        return Signal(
            timestamp=ts,
            market=market,
            timeframe=tf,
            strategy_id=self.strategy_id,
            strategy_version=self.strategy_version,
            action=SignalAction.BUY,
            strength=SignalStrength(strength=1.0, model_confidence=1.0),
            entry_zone=(close * 0.999, close * 1.001),
            features_used=(),
            indicators_used=(),
            regime=MarketRegime.UNKNOWN,
            reason=(
                f"scheduled DCA entry {state.entries_made + 1}/{max_entries} due "
                f"(interval elapsed, capital and stop conditions clear)"
            ),
            data_timestamp=data_ts,
            metadata={"suggested_notional": capital_per_entry},
        )
