"""`RiskConfiguration`: the versioned, validated, audited parameter set the
Risk Engine (`app/risk/pipeline.py`) evaluates every decision against.

Design constraints (see RISK_ENGINE.md "Absolute Rule" / "Risk Profiles"):
  - Every numeric limit is validated at construction (no NaN/Infinity/negative
    values, percentages in [0, 1]).
  - A fixed set of *hard platform ceilings* (module-level constants below)
    bound every profile, including AGGRESSIVE -- "AGGRESSIVE does not mean
    unlimited" is enforced here, not just documented.
  - Every configuration carries `version`/`created_at`/`updated_at`/`actor`/
    `change_reason` -- there is no way to construct one without an audit
    trail (see `RiskConfigChangeEvent` in `app/domain/risk.py`).
  - Safe defaults (`conservative()`/`default_safe()`) prioritize capital
    preservation, not theoretical maximum profit, per CLAUDE.md/RISK_ENGINE.md.
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.domain.risk import RiskProfileName

# ---------------------------------------------------------------------------
# Hard platform ceilings -- no RiskConfiguration, in any profile, may exceed
# these. These are not user-configurable; changing them is a code change,
# reviewed like any other, not a runtime configuration change.
# ---------------------------------------------------------------------------
HARD_MAX_RISK_PER_TRADE_PCT = 0.05
HARD_MAX_PORTFOLIO_EXPOSURE_PCT = 0.95
HARD_MAX_SINGLE_ASSET_EXPOSURE_PCT = 0.60
HARD_MAX_DRAWDOWN_PCT = 0.50
HARD_MIN_CASH_RESERVE_PCT = 0.05
HARD_MAX_DAILY_LOSS_PCT_OF_CAPITAL = 0.25
HARD_MAX_WEEKLY_LOSS_PCT_OF_CAPITAL = 0.40
HARD_MIN_RISK_REWARD_RATIO_FLOOR = 0.5  # a configured minimum RR may not go below this

# Live trading remains categorically disabled for this phase -- see
# docs/risk-engine.md Sec 0 and RISK_ENGINE.md. These are read once at import
# time; nothing in this module (or app/risk/*) may flip them at runtime.
LIVE_TRADING_ENABLED: bool = False
DEMO_ONLY: bool = True


def _finite(value: float, name: str) -> None:
    if math.isnan(value) or math.isinf(value):
        raise ValueError(f"{name} must be a finite number, got {value}")


def _non_negative(value: float, name: str) -> None:
    _finite(value, name)
    if value < 0:
        raise ValueError(f"{name} must be >= 0, got {value}")


def _fraction(value: float, name: str) -> None:
    _finite(value, name)
    if not (0.0 <= value <= 1.0):
        raise ValueError(f"{name} must be within [0, 1], got {value}")


def _positive(value: float, name: str) -> None:
    _finite(value, name)
    if value <= 0:
        raise ValueError(f"{name} must be > 0, got {value}")


@dataclass(frozen=True)
class RiskConfiguration:
    """A single, versioned, immutable risk configuration.

    Mutating limits means constructing a *new* `RiskConfiguration` (see
    `RiskConfiguration.revise`) -- there is no in-place setter, so every
    change is inherently a new audited version.
    """

    # --- Identity / audit -------------------------------------------------
    version: int
    created_at: datetime
    updated_at: datetime
    actor: str
    change_reason: str
    profile: RiskProfileName = RiskProfileName.CUSTOM

    # --- Capital controls ---------------------------------------------------
    max_total_trading_capital: float = 0.0
    max_per_trade_capital: float = 0.0
    max_portfolio_exposure_pct: float = 0.5
    max_single_asset_exposure_pct: float = 0.25
    cash_reserve_pct: float = 0.30
    strategy_allocations: dict[str, float] = field(default_factory=dict)

    # --- Loss / drawdown limits --------------------------------------------
    max_daily_loss: float = 0.0
    max_weekly_loss: float = 0.0
    max_drawdown_pct: float = 0.10
    daily_loss_reset_timezone: str = "UTC"

    # --- Position limits ----------------------------------------------------
    max_open_positions: int = 3
    max_positions_per_asset: int = 1
    max_position_size: float = 0.0  # notional cap, 0 == derive from other caps only
    max_turnover: float = 0.0  # notional/day, 0 == unlimited (subject to other caps)

    # --- Order frequency / duplicate protection -----------------------------
    max_orders_per_minute: int = 3
    max_orders_per_hour: int = 20
    max_orders_per_day: int = 50
    min_seconds_between_orders: float = 5.0
    duplicate_window_seconds: float = 60.0

    # --- Position sizing ------------------------------------------------------
    risk_per_trade_pct: float = 0.01
    min_risk_reward_ratio: float | None = 1.5
    stop_loss_required: bool = True
    atr_stop_multiplier: float = 2.0
    volatility_target_atr_pct: float = 2.0
    min_confidence_size_multiplier: float = 0.25

    # --- Market condition checks -----------------------------------------------
    max_spread_pct: float | None = 0.5
    max_spread_abs: float | None = None
    max_slippage_pct: float | None = 0.5
    max_volatility_atr_pct: float | None = 8.0
    min_liquidity_volume: float = 0.0
    max_pct_of_recent_volume: float = 0.05

    # --- Cooldown / loss-streak protection --------------------------------------
    cooldown_seconds_after_entry: float = 0.0
    cooldown_seconds_after_exit: float = 30.0
    cooldown_seconds_after_loss: float = 300.0
    cooldown_seconds_after_stop_loss: float = 600.0
    max_consecutive_losses: int = 4
    loss_streak_risk_multiplier: float = 0.5  # applied once streak threshold hit

    # --- Data staleness thresholds (seconds) ------------------------------------
    max_market_data_staleness_seconds: float = 120.0
    max_forecast_staleness_seconds: float = 900.0
    max_strategy_signal_staleness_seconds: float = 120.0
    max_llm_staleness_seconds: float = 900.0
    max_orderbook_staleness_seconds: float = 30.0
    max_portfolio_state_staleness_seconds: float = 30.0

    # --- Regime-based risk multipliers -----------------------------------------
    regime_risk_multipliers: dict[str, float] = field(
        default_factory=lambda: {
            "TRENDING_UP": 1.0,
            "TRENDING_DOWN": 0.5,
            "SIDEWAYS": 0.75,
            "HIGH_VOLATILITY": 0.4,
            "LOW_VOLATILITY": 1.0,
            "UNKNOWN": 0.0,
        }
    )

    # --- Evidence-based risk -----------------------------------------------------
    min_evidence_agreement_score: float = 0.4  # below this -> reject
    strong_evidence_agreement_score: float = 0.75  # at/above -> full allowed risk

    # --- Correlation / concentration --------------------------------------------
    correlation_threshold: float = 0.7
    correlated_group_max_exposure_pct: float = 0.35

    def __post_init__(self) -> None:
        _non_negative(self.max_total_trading_capital, "max_total_trading_capital")
        _non_negative(self.max_per_trade_capital, "max_per_trade_capital")
        if self.max_per_trade_capital > self.max_total_trading_capital > 0:
            raise ValueError("max_per_trade_capital cannot exceed max_total_trading_capital")
        _fraction(self.max_portfolio_exposure_pct, "max_portfolio_exposure_pct")
        _fraction(self.max_single_asset_exposure_pct, "max_single_asset_exposure_pct")
        _fraction(self.cash_reserve_pct, "cash_reserve_pct")

        _non_negative(self.max_daily_loss, "max_daily_loss")
        _non_negative(self.max_weekly_loss, "max_weekly_loss")
        _fraction(self.max_drawdown_pct, "max_drawdown_pct")

        if self.max_open_positions < 0:
            raise ValueError("max_open_positions must be >= 0")
        if self.max_positions_per_asset < 0:
            raise ValueError("max_positions_per_asset must be >= 0")
        _non_negative(self.max_position_size, "max_position_size")
        _non_negative(self.max_turnover, "max_turnover")

        for name, int_value in (
            ("max_orders_per_minute", self.max_orders_per_minute),
            ("max_orders_per_hour", self.max_orders_per_hour),
            ("max_orders_per_day", self.max_orders_per_day),
        ):
            if int_value < 0:
                raise ValueError(f"{name} must be >= 0")
        _non_negative(self.min_seconds_between_orders, "min_seconds_between_orders")

        _fraction(self.risk_per_trade_pct, "risk_per_trade_pct")
        if self.min_risk_reward_ratio is not None:
            _positive(self.min_risk_reward_ratio, "min_risk_reward_ratio")
            if self.min_risk_reward_ratio < HARD_MIN_RISK_REWARD_RATIO_FLOOR:
                raise ValueError(
                    f"min_risk_reward_ratio may not go below the hard floor "
                    f"{HARD_MIN_RISK_REWARD_RATIO_FLOOR}"
                )
        _positive(self.atr_stop_multiplier, "atr_stop_multiplier")
        _positive(self.volatility_target_atr_pct, "volatility_target_atr_pct")
        _fraction(self.min_confidence_size_multiplier, "min_confidence_size_multiplier")

        if self.max_spread_pct is not None:
            _non_negative(self.max_spread_pct, "max_spread_pct")
        if self.max_spread_abs is not None:
            _non_negative(self.max_spread_abs, "max_spread_abs")
        if self.max_slippage_pct is not None:
            _non_negative(self.max_slippage_pct, "max_slippage_pct")
        if self.max_volatility_atr_pct is not None:
            _non_negative(self.max_volatility_atr_pct, "max_volatility_atr_pct")
        _non_negative(self.min_liquidity_volume, "min_liquidity_volume")
        _fraction(self.max_pct_of_recent_volume, "max_pct_of_recent_volume")

        cooldown_fields: tuple[tuple[str, float], ...] = (
            ("cooldown_seconds_after_entry", self.cooldown_seconds_after_entry),
            ("cooldown_seconds_after_exit", self.cooldown_seconds_after_exit),
            ("cooldown_seconds_after_loss", self.cooldown_seconds_after_loss),
            ("cooldown_seconds_after_stop_loss", self.cooldown_seconds_after_stop_loss),
        )
        for name, value in cooldown_fields:
            _non_negative(value, name)
        if self.max_consecutive_losses < 0:
            raise ValueError("max_consecutive_losses must be >= 0")
        _fraction(self.loss_streak_risk_multiplier, "loss_streak_risk_multiplier")

        staleness_fields: tuple[tuple[str, float], ...] = (
            ("max_market_data_staleness_seconds", self.max_market_data_staleness_seconds),
            ("max_forecast_staleness_seconds", self.max_forecast_staleness_seconds),
            ("max_strategy_signal_staleness_seconds", self.max_strategy_signal_staleness_seconds),
            ("max_llm_staleness_seconds", self.max_llm_staleness_seconds),
            ("max_orderbook_staleness_seconds", self.max_orderbook_staleness_seconds),
            (
                "max_portfolio_state_staleness_seconds",
                self.max_portfolio_state_staleness_seconds,
            ),
        )
        for name, value in staleness_fields:
            _positive(value, name)

        for regime, mult in self.regime_risk_multipliers.items():
            _fraction(mult, f"regime_risk_multipliers[{regime}]")

        _fraction(self.min_evidence_agreement_score, "min_evidence_agreement_score")
        _fraction(self.strong_evidence_agreement_score, "strong_evidence_agreement_score")
        if self.min_evidence_agreement_score > self.strong_evidence_agreement_score:
            raise ValueError(
                "min_evidence_agreement_score cannot exceed strong_evidence_agreement_score"
            )

        _fraction(self.correlation_threshold, "correlation_threshold")
        _fraction(self.correlated_group_max_exposure_pct, "correlated_group_max_exposure_pct")

        total_allocation = sum(self.strategy_allocations.values())
        if total_allocation - (1.0 - self.cash_reserve_pct) > 1e-9:
            raise ValueError(
                "sum(strategy_allocations) cannot exceed 1 - cash_reserve_pct "
                f"({1.0 - self.cash_reserve_pct}); got {total_allocation}"
            )
        for strategy_id, alloc in self.strategy_allocations.items():
            _fraction(alloc, f"strategy_allocations[{strategy_id}]")

        # --- Hard platform ceilings: no profile, including AGGRESSIVE/CUSTOM,
        # may exceed these. Enforced unconditionally, every construction.
        if self.risk_per_trade_pct > HARD_MAX_RISK_PER_TRADE_PCT:
            raise ValueError(
                f"risk_per_trade_pct {self.risk_per_trade_pct} exceeds hard ceiling "
                f"{HARD_MAX_RISK_PER_TRADE_PCT}"
            )
        if self.max_portfolio_exposure_pct > HARD_MAX_PORTFOLIO_EXPOSURE_PCT:
            raise ValueError(
                f"max_portfolio_exposure_pct {self.max_portfolio_exposure_pct} exceeds hard "
                f"ceiling {HARD_MAX_PORTFOLIO_EXPOSURE_PCT}"
            )
        if self.max_single_asset_exposure_pct > HARD_MAX_SINGLE_ASSET_EXPOSURE_PCT:
            raise ValueError(
                f"max_single_asset_exposure_pct {self.max_single_asset_exposure_pct} exceeds "
                f"hard ceiling {HARD_MAX_SINGLE_ASSET_EXPOSURE_PCT}"
            )
        if self.max_drawdown_pct > HARD_MAX_DRAWDOWN_PCT:
            raise ValueError(
                f"max_drawdown_pct {self.max_drawdown_pct} exceeds hard ceiling "
                f"{HARD_MAX_DRAWDOWN_PCT}"
            )
        if self.cash_reserve_pct < HARD_MIN_CASH_RESERVE_PCT:
            raise ValueError(
                f"cash_reserve_pct {self.cash_reserve_pct} is below the hard minimum "
                f"{HARD_MIN_CASH_RESERVE_PCT}"
            )
        if (
            self.max_total_trading_capital > 0
            and self.max_daily_loss
            > self.max_total_trading_capital * HARD_MAX_DAILY_LOSS_PCT_OF_CAPITAL
        ):
            raise ValueError(
                "max_daily_loss exceeds the hard ceiling of "
                f"{HARD_MAX_DAILY_LOSS_PCT_OF_CAPITAL:.0%} of max_total_trading_capital"
            )
        if (
            self.max_total_trading_capital > 0
            and self.max_weekly_loss
            > self.max_total_trading_capital * HARD_MAX_WEEKLY_LOSS_PCT_OF_CAPITAL
        ):
            raise ValueError(
                "max_weekly_loss exceeds the hard ceiling of "
                f"{HARD_MAX_WEEKLY_LOSS_PCT_OF_CAPITAL:.0%} of max_total_trading_capital"
            )

    @property
    def deployable_capital(self) -> float:
        """Trading capital minus the mandatory cash reserve -- the reserve is
        never automatically deployed (RISK_ENGINE.md 'Cash Reserve')."""
        return self.max_total_trading_capital * (1.0 - self.cash_reserve_pct)

    def revise(
        self, *, actor: str, reason: str, now: datetime | None = None, **overrides: object
    ) -> RiskConfiguration:
        """Construct the next version of this configuration. Every change is
        authenticated (`actor`) and requires a `reason` -- there is no silent
        override path (RISK_ENGINE.md 'No Silent Overrides')."""
        if not actor:
            raise ValueError("actor is required to revise a RiskConfiguration")
        if not reason:
            raise ValueError("reason is required to revise a RiskConfiguration")
        ts = now or datetime.now(UTC)
        current = dataclasses.asdict(self)
        current.update(overrides)
        current["version"] = self.version + 1
        current["created_at"] = self.created_at
        current["updated_at"] = ts
        current["actor"] = actor
        current["change_reason"] = reason
        return RiskConfiguration(**current)


def _base(
    *,
    total_capital: float,
    actor: str,
    reason: str,
    now: datetime | None,
) -> dict[str, object]:
    ts = now or datetime.now(UTC)
    return {
        "version": 1,
        "created_at": ts,
        "updated_at": ts,
        "actor": actor,
        "change_reason": reason,
        "max_total_trading_capital": total_capital,
    }


def conservative(
    total_capital: float,
    *,
    actor: str = "system",
    reason: str = "default conservative profile",
    now: datetime | None = None,
) -> RiskConfiguration:
    kwargs = _base(total_capital=total_capital, actor=actor, reason=reason, now=now)
    return RiskConfiguration(
        profile=RiskProfileName.CONSERVATIVE,
        max_per_trade_capital=total_capital * 0.05,
        max_portfolio_exposure_pct=0.30,
        max_single_asset_exposure_pct=0.15,
        cash_reserve_pct=0.50,
        max_daily_loss=total_capital * 0.01,
        max_weekly_loss=total_capital * 0.03,
        max_drawdown_pct=0.05,
        max_open_positions=2,
        max_positions_per_asset=1,
        risk_per_trade_pct=0.0025,
        min_risk_reward_ratio=2.0,
        max_consecutive_losses=3,
        **kwargs,  # type: ignore[arg-type]
    )


def balanced(
    total_capital: float,
    *,
    actor: str = "system",
    reason: str = "default balanced profile",
    now: datetime | None = None,
) -> RiskConfiguration:
    kwargs = _base(total_capital=total_capital, actor=actor, reason=reason, now=now)
    return RiskConfiguration(
        profile=RiskProfileName.BALANCED,
        max_per_trade_capital=total_capital * 0.10,
        max_portfolio_exposure_pct=0.50,
        max_single_asset_exposure_pct=0.25,
        cash_reserve_pct=0.30,
        max_daily_loss=total_capital * 0.02,
        max_weekly_loss=total_capital * 0.05,
        max_drawdown_pct=0.10,
        max_open_positions=3,
        max_positions_per_asset=1,
        risk_per_trade_pct=0.01,
        min_risk_reward_ratio=1.5,
        max_consecutive_losses=4,
        **kwargs,  # type: ignore[arg-type]
    )


def aggressive(
    total_capital: float,
    *,
    actor: str = "system",
    reason: str = "default aggressive profile",
    now: datetime | None = None,
) -> RiskConfiguration:
    """AGGRESSIVE is still bounded by the module's hard ceilings -- it is a
    *larger allowance within safe bounds*, never 'unlimited' (RISK_ENGINE.md
    'Risk Profiles')."""
    kwargs = _base(total_capital=total_capital, actor=actor, reason=reason, now=now)
    return RiskConfiguration(
        profile=RiskProfileName.AGGRESSIVE,
        max_per_trade_capital=total_capital * 0.20,
        max_portfolio_exposure_pct=HARD_MAX_PORTFOLIO_EXPOSURE_PCT,
        max_single_asset_exposure_pct=HARD_MAX_SINGLE_ASSET_EXPOSURE_PCT,
        cash_reserve_pct=HARD_MIN_CASH_RESERVE_PCT,
        max_daily_loss=total_capital * HARD_MAX_DAILY_LOSS_PCT_OF_CAPITAL,
        max_weekly_loss=total_capital * HARD_MAX_WEEKLY_LOSS_PCT_OF_CAPITAL,
        max_drawdown_pct=HARD_MAX_DRAWDOWN_PCT,
        max_open_positions=6,
        max_positions_per_asset=2,
        risk_per_trade_pct=HARD_MAX_RISK_PER_TRADE_PCT,
        min_risk_reward_ratio=HARD_MIN_RISK_REWARD_RATIO_FLOOR,
        max_consecutive_losses=5,
        **kwargs,  # type: ignore[arg-type]
    )


def default_safe(
    total_capital: float, *, actor: str = "system", now: datetime | None = None
) -> RiskConfiguration:
    """The platform's out-of-the-box default. Deliberately conservative --
    per CLAUDE.md/RISK_ENGINE.md, defaults prioritize capital preservation,
    not theoretical maximum profit."""
    return conservative(total_capital, actor=actor, reason="platform safe default", now=now)


PROFILE_FACTORIES = {
    RiskProfileName.CONSERVATIVE: conservative,
    RiskProfileName.BALANCED: balanced,
    RiskProfileName.AGGRESSIVE: aggressive,
}
