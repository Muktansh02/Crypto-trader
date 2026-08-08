"""The Strategy interface (`IStrategy`) and its configuration/versioning models.

Design constraints, enforced structurally (see tests/security/):
  - A strategy's public surface never receives an exchange adapter, DB
    session, or API credentials — only read-only, already-validated domain
    objects (`MarketDataWindow`, `PositionState`, `FeatureSet`).
  - A strategy can only *return* a `Signal`. There is no method on
    `IStrategy` or anything it is given that can place an order, write to a
    database, or mutate the position/portfolio it was handed.
  - `on_order_update` / `on_position_update` are notification-only callbacks
    (they return None) — a strategy may update its own internal state (e.g.
    an active DCA schedule) but cannot act on the notification directly.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, ClassVar

from app.domain.position import PositionState
from app.domain.signal import MarketRegime, Signal
from app.strategies.features.pipeline import FeatureSet
from app.strategies.market_types import MarketDataWindow, Timeframe


class ParameterType(str, Enum):
    INT = "int"
    FLOAT = "float"
    BOOL = "bool"
    STRING = "string"


@dataclass(frozen=True)
class ParameterSpec:
    """Schema for one configurable strategy parameter.

    Per CLAUDE.md's task instructions ("Parameter Management"): every
    parameter must declare type/default/min/max/description so configuration
    is validated, not just accepted blindly.
    """

    name: str
    type: ParameterType
    default: Any
    description: str
    minimum: float | None = None
    maximum: float | None = None

    def validate(self, value: Any) -> None:
        if self.type is ParameterType.INT and not isinstance(value, int):
            raise ValueError(f"{self.name}: expected int, got {type(value).__name__}")
        if self.type is ParameterType.FLOAT and not isinstance(value, int | float):
            raise ValueError(f"{self.name}: expected float, got {type(value).__name__}")
        if self.type is ParameterType.BOOL and not isinstance(value, bool):
            raise ValueError(f"{self.name}: expected bool, got {type(value).__name__}")
        if self.type is ParameterType.STRING and not isinstance(value, str):
            raise ValueError(f"{self.name}: expected str, got {type(value).__name__}")
        if self.minimum is not None and isinstance(value, int | float) and value < self.minimum:
            raise ValueError(f"{self.name}: {value} < minimum {self.minimum}")
        if self.maximum is not None and isinstance(value, int | float) and value > self.maximum:
            raise ValueError(f"{self.name}: {value} > maximum {self.maximum}")


class StrategyStatus(str, Enum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    DISABLED = "DISABLED"
    ARCHIVED = "ARCHIVED"


@dataclass(frozen=True)
class StrategyConfig:
    """A versioned, validated configuration for one strategy instance.

    Mirrors the `StrategyDefinition` / `StrategyVersion` / `StrategyConfiguration`
    entities documented in DATABASE.md — persistence (DB-backed storage,
    Phase 1 dependency) is not implemented yet; this is the in-memory shape
    those tables will map to.
    """

    strategy_id: str
    strategy_version: str
    parameters: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    owner: str = "system"
    status: StrategyStatus = StrategyStatus.DRAFT

    def get(self, name: str, default: Any = None) -> Any:
        return self.parameters.get(name, default)


def build_config(
    param_specs: list[ParameterSpec],
    *,
    strategy_id: str,
    strategy_version: str,
    overrides: dict[str, Any] | None = None,
    owner: str = "system",
    status: StrategyStatus = StrategyStatus.DRAFT,
    now: datetime | None = None,
) -> StrategyConfig:
    """Build a validated `StrategyConfig` from parameter specs + overrides.

    Unknown override keys are rejected; every value is validated against its
    spec (type + min/max) before the config is considered constructible.
    """
    from app.strategies.market_types import utcnow

    overrides = overrides or {}
    known = {spec.name for spec in param_specs}
    unknown = set(overrides) - known
    if unknown:
        raise ValueError(f"unknown parameters for {strategy_id}: {sorted(unknown)}")

    resolved: dict[str, Any] = {}
    for spec in param_specs:
        value = overrides.get(spec.name, spec.default)
        spec.validate(value)
        resolved[spec.name] = value

    ts = now or utcnow()
    return StrategyConfig(
        strategy_id=strategy_id,
        strategy_version=strategy_version,
        parameters=resolved,
        created_at=ts,
        updated_at=ts,
        owner=owner,
        status=status,
    )


@dataclass(frozen=True)
class StrategyContext:
    """Everything a strategy is allowed to see for one evaluation step.

    Deliberately excludes: exchange adapters, DB sessions/repositories, API
    credentials, and any mutator for position/portfolio state. Multiple
    timeframes are supported via `windows` (keyed by Timeframe) so a strategy
    can declare and receive more than one, per "Multi-Timeframe Analysis" in
    docs/strategy-engine.md.
    """

    as_of: datetime
    primary_market: str
    windows: dict[Timeframe, MarketDataWindow]
    position: PositionState
    config: StrategyConfig

    def primary_window(self, timeframe: Timeframe) -> MarketDataWindow:
        if timeframe not in self.windows:
            raise KeyError(f"strategy did not receive required timeframe {timeframe}")
        return self.windows[timeframe]


@dataclass
class OrderUpdateEvent:
    order_id: str
    market: str
    status: str
    filled_quantity: float
    average_fill_price: float | None
    timestamp: datetime


@dataclass
class PositionUpdateEvent:
    position: PositionState
    timestamp: datetime


class IStrategy(ABC):
    """Base class every strategy implements.

    Lifecycle: `initialize()` once, then `on_market_data()` repeatedly (which
    internally calls `calculate_features()` then `generate_signal()`),
    receiving `on_order_update()` / `on_position_update()` notifications in
    between, and `shutdown()` once when retired.
    """

    #: Class-level strategy identifier, used by the registry (see registry.py)
    #: before an instance exists. Every concrete strategy must set this.
    STRATEGY_ID: ClassVar[str]

    #: Timeframes this strategy requires data for. Subclasses must override.
    required_timeframes: tuple[Timeframe, ...] = (Timeframe.H1,)

    #: Regimes this strategy is designed to trade in. Empty = regime-agnostic.
    preferred_regimes: tuple[MarketRegime, ...] = ()

    #: Minimum candles of history needed before this strategy can produce a
    #: non-HOLD signal (warm-up requirement).
    min_history_candles: int = 50

    def __init__(self, config: StrategyConfig) -> None:
        if config.strategy_id != self.strategy_id:
            raise ValueError(
                f"config strategy_id {config.strategy_id!r} does not match "
                f"strategy class id {self.strategy_id!r}"
            )
        self.config = config
        self._initialized = False

    @property
    @abstractmethod
    def strategy_id(self) -> str: ...

    @property
    @abstractmethod
    def strategy_version(self) -> str: ...

    @classmethod
    @abstractmethod
    def parameter_specs(cls) -> list[ParameterSpec]: ...

    def initialize(self) -> None:
        """Called once before the first `on_market_data`. Override for setup
        that needs the resolved config (e.g. precomputing derived thresholds).
        Must not perform I/O."""
        self._initialized = True

    def calculate_features(self, window: MarketDataWindow) -> FeatureSet:
        """Default feature calculation using the shared pipeline. Strategies
        may override to compute additional strategy-specific features, but
        should call `super().calculate_features()` first rather than
        recomputing shared indicators."""
        from app.strategies.features.pipeline import compute_features

        return compute_features(window)

    @abstractmethod
    def generate_signal(self, context: StrategyContext, features: FeatureSet) -> Signal:
        """Pure decision function: context + features -> Signal. Must not
        perform I/O and must be deterministic for the same inputs."""
        ...

    def on_market_data(self, context: StrategyContext) -> Signal:
        if not self._initialized:
            raise RuntimeError(f"{self.strategy_id}: initialize() must be called first")
        window = context.primary_window(self.required_timeframes[0])
        features = self.calculate_features(window)
        return self.generate_signal(context, features)

    def on_order_update(self, event: OrderUpdateEvent) -> None:
        """Notification-only hook. Default no-op; override to update internal
        bookkeeping (e.g. DCA entry count). Must not perform I/O."""
        return

    def on_position_update(self, event: PositionUpdateEvent) -> None:
        """Notification-only hook. Default no-op. Must not perform I/O."""
        return

    def shutdown(self) -> None:
        """Called once when the strategy instance is retired. Default no-op."""
        self._initialized = False


@dataclass(frozen=True)
class StrategyHealth:
    """Health signal for the alerting infrastructure (docs/strategy-engine.md
    "Strategy Health"). Computed externally from a rolling window of a
    strategy's recent signal history — not tracked by the strategy itself."""

    strategy_id: str
    strategy_version: str
    window_signal_count: int
    hold_ratio: float
    data_quality_failure_count: int
    is_healthy: bool
    issues: tuple[str, ...] = field(default_factory=tuple)
