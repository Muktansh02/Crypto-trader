"""Experiment configuration (task spec §"Experiment Matrix"/"Experiment
Config"). Version-controlled YAML files under `experiments/` at the repo
root are the source of truth for what an experiment *is* — nothing here is
hardcoded in Python. Once an experiment starts, its `ExperimentConfig` is
persisted verbatim (`app.db.models.Experiment.config`) and never silently
mutated (task spec §"Experiment Immutability") — see `runner.py`.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

from app.domain.market import CandleInterval

SOFTWARE_VERSION = "0.11.0"


class ExperimentVariant(str, Enum):
    """Ablation ladder (task spec §"Ablation Studies"). Each variant adds
    exactly one component on top of the previous one, so a diff between two
    adjacent variants isolates that component's contribution."""

    A_BASELINE = "A_BASELINE"  # no trading system at all (buy&hold/no-trade/naive)
    B_STRATEGY = "B_STRATEGY"  # Strategy Engine only
    C_STRATEGY_FORECAST = "C_STRATEGY_FORECAST"  # + Forecasting (ForecastAwareStrategy)
    D_STRATEGY_LLM = "D_STRATEGY_LLM"  # + AI Advisory (no forecast)
    E_STRATEGY_FORECAST_LLM = "E_STRATEGY_FORECAST_LLM"  # + Forecast + LLM
    F_FULL_RISK_CONTROLLED = "F_FULL_RISK_CONTROLLED"  # + full RiskEngine sizing/veto


class BaselineKind(str, Enum):
    BUY_AND_HOLD = "BUY_AND_HOLD"
    NO_TRADE = "NO_TRADE"
    NAIVE_MOMENTUM = "NAIVE_MOMENTUM"
    SMA_CROSSOVER = "SMA_CROSSOVER"
    NAIVE_FORECAST = "NAIVE_FORECAST"


class WindowType(str, Enum):
    EXPANDING = "expanding"
    ROLLING = "rolling"


class RiskProfileChoice(str, Enum):
    CONSERVATIVE = "conservative"
    BALANCED = "balanced"
    AGGRESSIVE = "aggressive"


class StrategySpec(BaseModel):
    """Which `IStrategy` (from `app.strategies.registry.default_registry()`)
    to run, with parameter overrides — never a new strategy implementation
    defined inline in config."""

    strategy_id: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class ForecastSpec(BaseModel):
    model_id: str = "baseline-naive"
    horizon_steps: int = 1
    require_direction_agreement: bool = True


class LLMSpec(BaseModel):
    """LLM model / prompt version pinning (task spec §"Experiment Matrix":
    LLM model, Prompt version). `use_real_provider=False` (default) forces
    the offline `MockLLMProvider` regardless of `LLM_OPENROUTER_API_KEY`,
    so an experiment never spends real money unless explicitly opted in —
    see `llm_replay.py`."""

    mode: str = "REALTIME_LIGHT"  # AnalysisMode value
    prompt_version: str = "decision-analysis-v1"
    use_real_provider: bool = False
    decision_cache_bucket_seconds: float = 3600.0


class FeeSpec(BaseModel):
    maker_bps: Decimal = Decimal("10")
    taker_bps: Decimal = Decimal("10")


class SlippageSpec(BaseModel):
    model: str = "fixed_pct"  # "fixed_pct" | "orderbook_aware"
    slippage_pct: Decimal = Decimal("0.0005")


class RiskSpec(BaseModel):
    profile: RiskProfileChoice = RiskProfileChoice.BALANCED
    max_position_size_pct: Decimal = Decimal("20")
    max_open_positions: int = 10
    max_capital_deployed_pct: Decimal = Decimal("100")

    @field_validator("max_capital_deployed_pct")
    @classmethod
    def _capital_ceiling(cls, v: Decimal) -> Decimal:
        # Experiment security (task spec §"Experiment Security"): configs
        # can never authorize more than 100% capital deployment — this is
        # the research-lab-local analogue of RiskConfiguration's own hard
        # platform ceilings (app/risk/config.py), which this value feeds.
        if v > Decimal("100"):
            raise ValueError("max_capital_deployed_pct cannot exceed 100 (experiment security)")
        return v


class WalkForwardSpec(BaseModel):
    enabled: bool = False
    window_type: WindowType = WindowType.EXPANDING
    train_period_days: int = 90
    test_period_days: int = 30
    step_days: int = 30


class SensitivitySpec(BaseModel):
    enabled: bool = False
    parameter: str | None = None
    values: list[float] = Field(default_factory=list)


class MonteCarloSpec(BaseModel):
    enabled: bool = False
    num_simulations: int = 1000


class MinimumSampleSpec(BaseModel):
    min_trades: int = 20
    min_evaluation_days: int = 30
    min_regimes_observed: int = 1


class TrainValTestSpec(BaseModel):
    """Task spec §"Train / Validation / Test Separation" /
    "Overfitting Detection". Disabled by default (an extra 2 backtests per
    experiment) — the walk-forward check already covers most of the
    same ground for experiments that enable it."""

    enabled: bool = False
    train_frac: float = 0.6
    validation_frac: float = 0.2
    test_frac: float = 0.2


class ExperimentConfig(BaseModel):
    """The full, immutable-once-started configuration for one experiment.
    Every field the task's "Experiment Matrix" section names is present
    (Experiment ID, Name, Market universe, Timeframe, Period, Strategy
    version, Forecast model, LLM model, Prompt version, Risk configuration,
    Fee configuration, Slippage configuration, Execution model, Capital,
    Initial balance, Start date, End date, Random seed, Software version)."""

    model_config = {"frozen": True, "extra": "forbid"}

    experiment_id: str
    name: str
    description: str = ""
    tags: tuple[str, ...] = ()

    market_universe: tuple[str, ...]
    timeframe: CandleInterval
    exchange: str = "coindcx"
    base_currency: str = "USDT"

    start: dt.datetime
    end: dt.datetime

    strategy: StrategySpec
    forecast: ForecastSpec = Field(default_factory=ForecastSpec)
    llm: LLMSpec = Field(default_factory=LLMSpec)
    risk: RiskSpec = Field(default_factory=RiskSpec)
    fees: FeeSpec = Field(default_factory=FeeSpec)
    slippage: SlippageSpec = Field(default_factory=SlippageSpec)
    execution_model_version: str = "v1-orderbook-or-synthetic-candle-liquidity"

    initial_capital: Decimal = Decimal("100000")
    random_seed: int = 42

    variants: tuple[ExperimentVariant, ...] = (
        ExperimentVariant.A_BASELINE,
        ExperimentVariant.B_STRATEGY,
    )
    baseline_kinds: tuple[BaselineKind, ...] = (
        BaselineKind.BUY_AND_HOLD,
        BaselineKind.NO_TRADE,
        BaselineKind.NAIVE_MOMENTUM,
        BaselineKind.SMA_CROSSOVER,
    )

    walk_forward: WalkForwardSpec = Field(default_factory=WalkForwardSpec)
    sensitivity: SensitivitySpec = Field(default_factory=SensitivitySpec)
    monte_carlo: MonteCarloSpec = Field(default_factory=MonteCarloSpec)
    minimum_sample: MinimumSampleSpec = Field(default_factory=MinimumSampleSpec)
    overfitting_check: TrainValTestSpec = Field(default_factory=TrainValTestSpec)

    software_version: str = SOFTWARE_VERSION

    @field_validator("market_universe")
    @classmethod
    def _non_empty_universe(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        if not v:
            raise ValueError("market_universe must name at least one market")
        return v

    @model_validator(mode="after")
    def _period_and_safety(self) -> ExperimentConfig:
        if self.start >= self.end:
            raise ValueError("start must be before end")
        if self.initial_capital <= 0:
            raise ValueError("initial_capital must be positive")
        # Experiment security (task spec §"Experiment Security"): a config
        # can never enable live trading or disable risk limits — there is no
        # field on this model that could do either (no `live_trading`
        # toggle exists at all), so this is a structural, not a runtime,
        # guarantee. This assertion documents and pins that guarantee.
        assert not hasattr(self, "live_trading_enabled")
        assert not hasattr(self, "disable_risk_limits")
        return self


@dataclass(frozen=True)
class LoadedExperimentConfig:
    config: ExperimentConfig
    source_path: str
    raw_yaml: str


def load_experiment_config(path: str | Path) -> LoadedExperimentConfig:
    """Load and validate an `ExperimentConfig` from a YAML file
    (`experiments/*.yaml`). Never hardcode an experiment in Python — see
    task spec §"Experiment Config"."""
    p = Path(path)
    raw = p.read_text()
    data = yaml.safe_load(raw) or {}
    config = ExperimentConfig.model_validate(data)
    return LoadedExperimentConfig(config=config, source_path=str(p), raw_yaml=raw)


def config_fingerprint(config: ExperimentConfig) -> str:
    """A stable hash of the full config — used to prove two runs used
    byte-identical configuration (task spec §"Result Reproducibility")."""
    import hashlib

    payload = config.model_dump_json(exclude={"experiment_id", "name", "description", "tags"})
    return hashlib.sha256(payload.encode()).hexdigest()[:16]
