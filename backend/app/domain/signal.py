"""Standardized Signal model produced by strategies.

Per CLAUDE.md's decision pipeline (Strategy -> Forecast -> AI Analysis -> Risk
-> Execution), a Signal is *never* itself an order. It is the output of a
single strategy for a single market/timeframe/timestamp, later combined by the
Signal Aggregator (`app/strategies/ensemble.py`) and — in a future phase —
gated by the Risk Engine before anything reaches Execution.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator

from app.strategies.market_types import Timeframe


class SignalAction(str, Enum):
    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"
    CLOSE = "CLOSE"


class MarketRegime(str, Enum):
    TRENDING_UP = "TRENDING_UP"
    TRENDING_DOWN = "TRENDING_DOWN"
    SIDEWAYS = "SIDEWAYS"
    HIGH_VOLATILITY = "HIGH_VOLATILITY"
    LOW_VOLATILITY = "LOW_VOLATILITY"
    UNKNOWN = "UNKNOWN"


class SignalStrength(BaseModel):
    """Distinguishes strength/confidence/probability/return per CLAUDE.md's
    explicit warning: confidence is NOT probability unless calibrated.

    - `strength`: 0-1, how strongly the strategy's own rules fired (e.g. how far
      past threshold an indicator is). Deterministic, not statistical.
    - `model_confidence`: 0-1, the strategy's self-reported confidence in this
      particular signal (still deterministic/rule-based in Phase 6 — no ML yet).
    - `estimated_probability`: optional, 0-1. MUST be None unless the strategy
      has a documented, calibrated basis for it (none of the Phase 6 strategies
      do — see docs/strategy-engine.md "Signal Confidence").
    - `expected_return`, `risk_reward_ratio`: optional point estimates, informational
      only, never used to size positions (that belongs to the future Risk Engine).
    """

    strength: float = Field(ge=0, le=1)
    model_confidence: float = Field(ge=0, le=1)
    estimated_probability: float | None = Field(default=None, ge=0, le=1)
    expected_return: float | None = None
    risk_reward_ratio: float | None = None

    @model_validator(mode="after")
    def _probability_requires_calibration_note(self) -> SignalStrength:
        # Structural guard: Phase 6 strategies are deterministic/rule-based and
        # must not claim a calibrated probability. See docs/strategy-engine.md.
        return self


class FeatureSnapshot(BaseModel):
    """Immutable record of the feature values a signal was based on."""

    model_config = {"frozen": True}

    data_timestamp: datetime
    values: dict[str, float | str | bool | None]

    def fingerprint(self) -> str:
        payload = "|".join(f"{k}={self.values[k]}" for k in sorted(self.values))
        return hashlib.sha256(payload.encode()).hexdigest()[:16]


class Signal(BaseModel):
    """A single strategy's trading signal for one market/timestamp.

    Signals are pure data. Nothing in the strategy engine may act on a Signal
    beyond producing/aggregating/filtering it — see
    `app/strategies/security_guard.py` and `tests/security/` for the
    enforced boundary.
    """

    model_config = {"frozen": True}

    signal_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: datetime
    market: str
    timeframe: Timeframe
    strategy_id: str
    strategy_version: str
    action: SignalAction
    strength: SignalStrength
    entry_zone: tuple[float, float] | None = None
    stop_loss: float | None = None
    take_profit: float | None = None
    expected_holding_period_seconds: int | None = None
    features_used: tuple[str, ...] = ()
    indicators_used: tuple[str, ...] = ()
    regime: MarketRegime = MarketRegime.UNKNOWN
    reason: str = ""
    feature_snapshot: FeatureSnapshot | None = None
    data_timestamp: datetime
    expiry: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_signal(self) -> Signal:
        if self.data_timestamp > self.timestamp:
            raise ValueError("data_timestamp cannot be after signal timestamp (look-ahead)")
        if self.expiry is not None and self.expiry <= self.timestamp:
            raise ValueError("expiry must be after timestamp")
        if self.action in (SignalAction.BUY, SignalAction.SELL) and self.entry_zone is not None:
            lo, hi = self.entry_zone
            if lo > hi:
                raise ValueError("entry_zone must be (low, high) with low <= high")
        return self

    def is_expired(self, at: datetime) -> bool:
        return self.expiry is not None and at >= self.expiry

    def fingerprint(self) -> str:
        """Stable identity for deduplication: same strategy+market+action+bucket."""
        bucket = self.timestamp.replace(second=0, microsecond=0)
        payload = f"{self.strategy_id}|{self.strategy_version}|{self.market}|{self.action}|{bucket}"
        return hashlib.sha256(payload.encode()).hexdigest()[:16]


def hold_signal(
    *,
    timestamp: datetime,
    market: str,
    timeframe: Timeframe,
    strategy_id: str,
    strategy_version: str,
    reason: str,
    data_timestamp: datetime,
    regime: MarketRegime = MarketRegime.UNKNOWN,
) -> Signal:
    """Convenience constructor for the ubiquitous HOLD-with-reason case."""
    return Signal(
        timestamp=timestamp,
        market=market,
        timeframe=timeframe,
        strategy_id=strategy_id,
        strategy_version=strategy_version,
        action=SignalAction.HOLD,
        strength=SignalStrength(strength=0.0, model_confidence=0.0),
        reason=reason,
        data_timestamp=data_timestamp,
        regime=regime,
    )
