"""Individual Risk Engine gate checks (RISK_ENGINE.md 'Risk Pipeline').

Every function is pure: given inputs, it returns `None` if the check passes
or a `TriggeredRule` describing what failed if it doesn't. `pipeline.py`
sequences these and decides REJECT vs. REDUCE vs. continue based on which
rules fire. Nothing here mutates state or knows about the capital ledger --
that keeps each rule independently unit-testable with plain objects, per
TESTING.md's requirement that `risk/` be testable without infrastructure.
"""

from __future__ import annotations

from datetime import datetime

from app.domain.risk import RuleSeverity, TriggeredRule
from app.domain.signal import SignalAction
from app.risk.config import RiskConfiguration
from app.risk.context import RiskDecisionContext

_EPSILON = 1e-9


def _rule(
    rule_id: str, description: str, severity: RuleSeverity, detail: str = ""
) -> TriggeredRule:
    return TriggeredRule(rule_id=rule_id, description=description, severity=severity, detail=detail)


def _staleness_violation(
    *, label: str, rule_id: str, timestamp: datetime | None, as_of: datetime, max_seconds: float
) -> TriggeredRule | None:
    if timestamp is None:
        return None  # that source isn't in use for this decision (e.g. no forecast yet)
    age = (as_of - timestamp).total_seconds()
    if age < 0:
        return _rule(
            rule_id, f"{label} timestamp is in the future", RuleSeverity.CRITICAL, f"age={age:.1f}s"
        )
    if age > max_seconds:
        return _rule(
            rule_id,
            f"{label} is stale",
            RuleSeverity.CRITICAL,
            f"age={age:.1f}s > max={max_seconds:.1f}s",
        )
    return None


def check_data_quality(ctx: RiskDecisionContext, cfg: RiskConfiguration) -> list[TriggeredRule]:
    """Data Quality Gate (RISK_ENGINE.md/task 'Data Quality Gate'). Never
    silently trades on stale/invalid/missing data -- every failure here is
    reported explicitly, and any non-empty result means REJECT."""
    violations: list[TriggeredRule] = []

    if ctx.current_price <= 0 or ctx.current_price != ctx.current_price:  # NaN check
        violations.append(
            _rule("DATA_INVALID_PRICE", "current price is invalid", RuleSeverity.CRITICAL)
        )

    if not ctx.portfolio_state_consistent:
        violations.append(
            _rule(
                "DATA_PORTFOLIO_INCONSISTENT",
                "portfolio state is inconsistent",
                RuleSeverity.CRITICAL,
            )
        )

    for label, rule_id, ts, max_seconds in (
        (
            "market data",
            "DATA_STALE_MARKET",
            ctx.market_data_timestamp,
            cfg.max_market_data_staleness_seconds,
        ),
        (
            "strategy signal",
            "DATA_STALE_SIGNAL",
            ctx.effective_strategy_signal_timestamp,
            cfg.max_strategy_signal_staleness_seconds,
        ),
        (
            "forecast",
            "DATA_STALE_FORECAST",
            ctx.forecast_timestamp,
            cfg.max_forecast_staleness_seconds,
        ),
        ("LLM analysis", "DATA_STALE_LLM", ctx.llm_timestamp, cfg.max_llm_staleness_seconds),
        (
            "order book",
            "DATA_STALE_ORDERBOOK",
            ctx.orderbook_timestamp,
            cfg.max_orderbook_staleness_seconds,
        ),
        (
            "portfolio state",
            "DATA_STALE_PORTFOLIO",
            ctx.portfolio_state_timestamp,
            cfg.max_portfolio_state_staleness_seconds,
        ),
    ):
        violation = _staleness_violation(
            label=label, rule_id=rule_id, timestamp=ts, as_of=ctx.as_of, max_seconds=max_seconds
        )
        if violation is not None:
            violations.append(violation)

    if (
        ctx.spread_pct is None
        and cfg.max_spread_pct is not None
        and ctx.signal.action
        in (
            SignalAction.BUY,
            SignalAction.SELL,
        )
    ):
        violations.append(
            _rule(
                "DATA_SPREAD_UNAVAILABLE", "spread required but unavailable", RuleSeverity.WARNING
            )
        )

    return violations


def check_short_not_allowed(ctx: RiskDecisionContext) -> TriggeredRule | None:
    """SPOT ONLY: a SELL while flat would open a short, which this platform
    does not support (RISK_ENGINE.md/task 'Stop Validation')."""
    if ctx.signal.action is SignalAction.SELL and ctx.position.is_flat:
        return _rule(
            "SHORT_NOT_SUPPORTED",
            "SELL while flat would open a short position; platform is spot-only",
            RuleSeverity.CRITICAL,
        )
    return None


def validate_stop_loss(ctx: RiskDecisionContext, cfg: RiskConfiguration) -> TriggeredRule | None:
    """For an autonomous BUY (entry), a protective stop-loss must normally
    exist and must sit below entry (RISK_ENGINE.md/task 'Stop-Loss
    Required'/'Stop Validation')."""
    if ctx.signal.action is not SignalAction.BUY:
        return None
    stop = ctx.signal.stop_loss
    if stop is None:
        if cfg.stop_loss_required and not ctx.allow_missing_stop_loss:
            return _rule(
                "STOP_LOSS_REQUIRED",
                "no valid stop-loss provided for an autonomous BUY",
                RuleSeverity.CRITICAL,
            )
        return None
    entry = ctx.effective_entry_price
    if stop >= entry:
        return _rule(
            "STOP_LOSS_INVALID_DIRECTION",
            "stop-loss must be below entry for a BUY",
            RuleSeverity.CRITICAL,
            f"stop={stop} entry={entry}",
        )
    return None


def validate_take_profit(ctx: RiskDecisionContext) -> TriggeredRule | None:
    if ctx.signal.action is not SignalAction.BUY or ctx.signal.take_profit is None:
        return None
    entry = ctx.effective_entry_price
    if ctx.signal.take_profit <= entry:
        return _rule(
            "TAKE_PROFIT_INVALID_DIRECTION",
            "take-profit must be above entry for a BUY",
            RuleSeverity.CRITICAL,
            f"take_profit={ctx.signal.take_profit} entry={entry}",
        )
    return None


def compute_risk_reward(
    entry: float, stop: float | None, take_profit: float | None
) -> float | None:
    if stop is None or take_profit is None:
        return None
    risk = abs(entry - stop)
    reward = abs(take_profit - entry)
    if risk <= _EPSILON:
        return None
    return reward / risk


def check_risk_reward(ctx: RiskDecisionContext, cfg: RiskConfiguration) -> TriggeredRule | None:
    if ctx.signal.action is not SignalAction.BUY or cfg.min_risk_reward_ratio is None:
        return None
    rr = compute_risk_reward(
        ctx.effective_entry_price, ctx.signal.stop_loss, ctx.signal.take_profit
    )
    if rr is None:
        return None  # no take-profit configured -- not an error, just not RR-checkable
    if rr < cfg.min_risk_reward_ratio:
        return _rule(
            "RISK_REWARD_BELOW_MINIMUM",
            "risk/reward ratio below configured minimum",
            RuleSeverity.WARNING,
            f"rr={rr:.2f} < min={cfg.min_risk_reward_ratio:.2f}",
        )
    return None


def check_spread(ctx: RiskDecisionContext, cfg: RiskConfiguration) -> TriggeredRule | None:
    if ctx.signal.action not in (SignalAction.BUY, SignalAction.SELL):
        return None
    if (
        cfg.max_spread_abs is not None
        and ctx.spread_abs is not None
        and ctx.spread_abs > cfg.max_spread_abs
    ):
        return _rule(
            "SPREAD_EXCEEDS_ABSOLUTE_MAX",
            "absolute spread exceeds configured maximum",
            RuleSeverity.CRITICAL,
            f"spread={ctx.spread_abs} > max={cfg.max_spread_abs}",
        )
    if (
        cfg.max_spread_pct is not None
        and ctx.spread_pct is not None
        and ctx.spread_pct > cfg.max_spread_pct
    ):
        return _rule(
            "SPREAD_EXCEEDS_PCT_MAX",
            "percentage spread exceeds configured maximum",
            RuleSeverity.CRITICAL,
            f"spread_pct={ctx.spread_pct} > max={cfg.max_spread_pct}",
        )
    return None


def check_slippage(ctx: RiskDecisionContext, cfg: RiskConfiguration) -> TriggeredRule | None:
    if cfg.max_slippage_pct is None or ctx.expected_slippage_pct is None:
        return None
    if ctx.expected_slippage_pct > cfg.max_slippage_pct:
        return _rule(
            "SLIPPAGE_EXCEEDS_MAX",
            "expected slippage exceeds configured maximum",
            RuleSeverity.CRITICAL,
            f"slippage_pct={ctx.expected_slippage_pct} > max={cfg.max_slippage_pct}",
        )
    return None


def check_volatility(ctx: RiskDecisionContext, cfg: RiskConfiguration) -> TriggeredRule | None:
    if cfg.max_volatility_atr_pct is None or ctx.atr_pct is None:
        return None
    if ctx.atr_pct > cfg.max_volatility_atr_pct:
        return _rule(
            "VOLATILITY_EXCEEDS_MAX",
            "ATR% volatility exceeds configured maximum",
            RuleSeverity.WARNING,
            f"atr_pct={ctx.atr_pct} > max={cfg.max_volatility_atr_pct}",
        )
    return None


def check_liquidity(ctx: RiskDecisionContext, cfg: RiskConfiguration) -> TriggeredRule | None:
    if ctx.signal.action not in (SignalAction.BUY, SignalAction.SELL):
        return None
    if ctx.recent_volume is not None and ctx.recent_volume < cfg.min_liquidity_volume:
        return _rule(
            "LIQUIDITY_BELOW_MINIMUM",
            "recent volume below configured minimum liquidity",
            RuleSeverity.WARNING,
            f"volume={ctx.recent_volume} < min={cfg.min_liquidity_volume}",
        )
    return None


def evidence_based_multiplier(
    ctx: RiskDecisionContext, cfg: RiskConfiguration
) -> tuple[float, TriggeredRule | None]:
    """RISK_ENGINE.md/task 'Evidence-Based Risk': agreement score only
    influences risk *within strict bounds* -- never confidence=100% ->
    unlimited size, and weak/conflicted evidence rejects outright."""
    score = ctx.evidence_agreement_score
    if score is None:
        return 1.0, None
    if score < cfg.min_evidence_agreement_score:
        return 0.0, _rule(
            "EVIDENCE_AGREEMENT_TOO_LOW",
            "evidence agreement score below minimum -- conflicted/insufficient evidence",
            RuleSeverity.CRITICAL,
            f"score={score} < min={cfg.min_evidence_agreement_score}",
        )
    if score >= cfg.strong_evidence_agreement_score:
        return 1.0, None
    # Linear interpolation between min (partial risk) and strong (full risk).
    span = cfg.strong_evidence_agreement_score - cfg.min_evidence_agreement_score
    if span <= _EPSILON:
        return 1.0, None
    fraction = (score - cfg.min_evidence_agreement_score) / span
    return max(0.0, min(1.0, fraction)), None


def regime_multiplier(regime_name: str, cfg: RiskConfiguration) -> float:
    return cfg.regime_risk_multipliers.get(regime_name, 0.0)
