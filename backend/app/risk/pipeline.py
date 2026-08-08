"""`RiskEngine`: the mandatory, non-bypassable gate between Decision Context
and an Order Proposal (RISK_ENGINE.md 'Risk Pipeline').

    Decision Context -> RISK ENGINE -> REJECT | REDUCE | APPROVE -> Order Proposal

`evaluate()` runs the full ordered pipeline under a single lock so that
"evaluate + reserve capital" is one atomic operation -- no two concurrent
proposals can ever be approved against the same available capital (see
RISK_ENGINE.md/task 'Capital Reservation' and
`tests/unit/test_risk_capital_concurrency.py`).

ABSOLUTE RULE (enforced structurally, not just here): the engine can REJECT,
REDUCE, or APPROVE a proposal. It can never expand it -- `RiskDecision`
itself refuses to construct if `approved_* > requested_*`
(`app/domain/risk.py::RiskDecision._validate_never_increases`).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.domain.risk import (
    CircuitBreakerType,
    RiskConfigChangeEvent,
    RiskDecision,
    RiskStatus,
    RuleSeverity,
    TriggeredRule,
)
from app.domain.signal import SignalAction
from app.risk import position_sizing, rules
from app.risk.audit import RiskEventLog
from app.risk.config import DEMO_ONLY, LIVE_TRADING_ENABLED, RiskConfiguration
from app.risk.context import RiskDecisionContext
from app.risk.state import RiskEngineState

_EPSILON = 1e-9

# REPEATED_STRATEGY_LOSS is deliberately excluded from the global halt set:
# it is enforced per-strategy via `LossStreakTracker.pause()`/`is_paused()`
# (see Step 10 below) so one strategy's loss streak never blocks unrelated
# strategies. It is still tripped/recorded for observability and audit.
_GLOBAL_HALT_BREAKERS: frozenset[CircuitBreakerType] = frozenset(
    bt for bt in CircuitBreakerType if bt is not CircuitBreakerType.REPEATED_STRATEGY_LOSS
)


def _rule(
    rule_id: str, description: str, severity: RuleSeverity, detail: str = ""
) -> TriggeredRule:
    return TriggeredRule(rule_id=rule_id, description=description, severity=severity, detail=detail)


class RiskEngine:
    """Deterministic, config-driven, always-in-the-critical-path risk gate.

    Nothing in this class can place an order -- it returns a `RiskDecision`
    (approved quantity/capital + full explanation) to whatever future
    Execution Engine consumes it (`ROADMAP.md` Phase 6, not built yet). See
    `app/risk/security_guard.py` for the structural proof of that boundary,
    and `LIVE TRADING SAFETY` below.
    """

    def __init__(
        self,
        *,
        config: RiskConfiguration,
        state: RiskEngineState | None = None,
        audit: RiskEventLog | None = None,
    ) -> None:
        if LIVE_TRADING_ENABLED:  # pragma: no cover - defensive, structurally impossible today
            raise RuntimeError("LIVE_TRADING_ENABLED must be False for this build")
        self._config = config
        self._state = state or RiskEngineState(
            total_capital=config.max_total_trading_capital,
            daily_loss_reset_timezone=config.daily_loss_reset_timezone,
        )
        self._audit = audit or RiskEventLog()

    # -- Read-only accessors -------------------------------------------------

    @property
    def config(self) -> RiskConfiguration:
        return self._config

    @property
    def state(self) -> RiskEngineState:
        return self._state

    @property
    def audit_log(self) -> RiskEventLog:
        return self._audit

    @property
    def is_demo_only(self) -> bool:
        """Structural live-safety proof: this engine can never claim to be
        anything but demo/backtest/forward-test scoped."""
        return DEMO_ONLY and not LIVE_TRADING_ENABLED

    # -- Administrative controls (authenticated by caller, audit-logged) -----

    def update_config(self, new_config: RiskConfiguration, *, actor: str, reason: str) -> None:
        if new_config.version <= self._config.version:
            raise ValueError("new configuration must have a strictly greater version")
        with self._state.lock:
            old_version = self._config.version
            self._config = new_config
            self._state.capital.set_total(new_config.max_total_trading_capital)
        self._audit.log_config_change(
            RiskConfigChangeEvent(
                timestamp=new_config.updated_at,
                from_version=old_version,
                to_version=new_config.version,
                actor=actor,
                reason=reason,
            )
        )

    def activate_emergency_stop(self, *, actor: str, reason: str, at: datetime) -> None:
        with self._state.lock:
            self._state.emergency_stop.activate(actor=actor, reason=reason, at=at)
        for event in self._state.emergency_stop.events()[-1:]:
            self._audit.log_emergency_stop_event(event)

    def deactivate_emergency_stop(self, *, actor: str, reason: str, at: datetime) -> None:
        with self._state.lock:
            self._state.emergency_stop.deactivate(actor=actor, reason=reason, at=at)
        for event in self._state.emergency_stop.events()[-1:]:
            self._audit.log_emergency_stop_event(event)

    def enable_kill_switch(self) -> None:
        with self._state.lock:
            self._state.kill_switch.enable()

    def disable_kill_switch(self) -> None:
        with self._state.lock:
            self._state.kill_switch.disable()

    def reset_drawdown_halt(self, *, actor: str, reason: str) -> None:
        """Manual reset required after a drawdown halt (RISK_ENGINE.md/task
        'Drawdown Recovery' -- no automatic resume by default)."""
        with self._state.lock:
            self._state.drawdown.manual_reset()
        del actor, reason  # audit trail hook for a future admin-action log

    def resume_strategy(self, strategy_id: str) -> None:
        with self._state.lock:
            self._state.loss_streaks.resume(strategy_id)

    # -- Bookkeeping hooks for the (future) Execution Engine ------------------

    def update_equity(self, equity: float, *, at: datetime) -> None:
        """Mark-to-market equity update -> drives the drawdown circuit
        breaker. Intended to be called by whatever tracks realized+
        unrealized PnL once a Portfolio Service exists (`ROADMAP.md` Phase
        13); tests call it directly in the interim."""
        with self._state.lock:
            self._state.drawdown.update_equity(equity)
            if (
                not self._state.drawdown.halted
                and self._state.drawdown.drawdown_pct >= self._config.max_drawdown_pct
            ):
                self._state.drawdown.halted = True
                self._state.drawdown.halted_at = at
                self._state.drawdown.halted_reason = (
                    f"drawdown {self._state.drawdown.drawdown_pct:.2%} >= "
                    f"max {self._config.max_drawdown_pct:.2%}"
                )
                self._trip_breaker_locked(
                    CircuitBreakerType.MAX_DRAWDOWN,
                    reason=self._state.drawdown.halted_reason,
                    at=at,
                    current_value=self._state.drawdown.drawdown_pct,
                    threshold=self._config.max_drawdown_pct,
                )

    def release_capital(self, reservation_id: str) -> None:
        self._state.capital.release(reservation_id)

    def record_exit(
        self,
        *,
        market: str,
        strategy_id: str,
        exit_notional: float,
        realized_pnl: float,
        at: datetime,
        was_stop_loss: bool = False,
        reservation_id: str | None = None,
    ) -> None:
        """Called when a position is closed (by the future Execution Engine,
        or directly by backtest/tests today): releases exposure and any
        associated capital reservation, and updates loss/streak/cooldown
        trackers used by later evaluations."""
        with self._state.lock:
            self._state.positions.remove_position(
                market=market, strategy_id=strategy_id, amount=exit_notional
            )
            if reservation_id is not None:
                self._state.capital.release(reservation_id)
            self._state.loss_limits.record_realized_pnl(realized_pnl, at)
            was_win = realized_pnl > 0
            self._state.cooldown.record_exit(
                market, at, was_loss=not was_win, was_stop_loss=was_stop_loss
            )
            streak = self._state.loss_streaks.record_trade_result(strategy_id, was_win=was_win)
            if streak >= self._config.max_consecutive_losses > 0:
                self._state.loss_streaks.pause(strategy_id)
                self._trip_breaker_locked(
                    CircuitBreakerType.REPEATED_STRATEGY_LOSS,
                    reason=f"{strategy_id}: {streak} consecutive losses",
                    at=at,
                    current_value=float(streak),
                    threshold=float(self._config.max_consecutive_losses),
                )
            if not was_win and self._config.max_daily_loss > 0:
                self._state.loss_limits.roll_if_needed(at)
                if -self._state.loss_limits.realized_pnl_today >= self._config.max_daily_loss:
                    self._trip_breaker_locked(
                        CircuitBreakerType.DAILY_LOSS,
                        reason="daily realized loss limit reached",
                        at=at,
                        current_value=-self._state.loss_limits.realized_pnl_today,
                        threshold=self._config.max_daily_loss,
                    )

    def trip_circuit_breaker(
        self, breaker_type: CircuitBreakerType, *, reason: str, at: datetime
    ) -> None:
        """Manual/external trip point for breakers this engine cannot detect
        on its own (RAPID_LOSS, ABNORMAL_VOLATILITY, ABNORMAL_SPREAD,
        MARKET_DATA_FAILURE, EXECUTION_FAILURE, SYSTEM_HEALTH) -- these are
        signaled by whatever monitors those conditions (future Observability
        work, `ROADMAP.md` Phase 16) and simply reported here."""
        with self._state.lock:
            self._trip_breaker_locked(breaker_type, reason=reason, at=at)

    def reset_circuit_breaker(
        self, breaker_type: CircuitBreakerType, *, reason: str = "manual reset", at: datetime
    ) -> None:
        with self._state.lock:
            self._state.circuit_breakers.reset(breaker_type, at=at, reason=reason)
        for event in self._state.circuit_breakers.events()[-1:]:
            self._audit.log_circuit_breaker_event(event)

    def _trip_breaker_locked(
        self,
        breaker_type: CircuitBreakerType,
        *,
        reason: str,
        at: datetime,
        current_value: float | None = None,
        threshold: float | None = None,
    ) -> None:
        self._state.circuit_breakers.trip(
            breaker_type, reason=reason, at=at, current_value=current_value, threshold=threshold
        )
        for event in self._state.circuit_breakers.events()[-1:]:
            self._audit.log_circuit_breaker_event(event)

    # -- The gate --------------------------------------------------------------

    def evaluate(self, ctx: RiskDecisionContext) -> RiskDecision:
        with self._state.lock:
            decision = self._evaluate_locked(ctx)
        self._audit.log_decision(decision)
        return decision

    def _reject(
        self,
        ctx: RiskDecisionContext,
        *,
        requested_quantity: float,
        requested_capital: float,
        triggered: list[TriggeredRule],
        reason: str,
    ) -> RiskDecision:
        return RiskDecision(
            timestamp=ctx.as_of,
            market=ctx.market,
            strategy_id=ctx.strategy_id,
            signal_action=ctx.signal.action.value,
            original_signal_id=ctx.signal.signal_id,
            requested_quantity=max(0.0, requested_quantity),
            approved_quantity=0.0,
            requested_capital=max(0.0, requested_capital),
            approved_capital=0.0,
            risk_score=1.0,
            status=RiskStatus.REJECTED,
            reason=reason,
            triggered_rules=tuple(triggered),
            max_allowed_exposure=0.0,
            stop_loss=ctx.signal.stop_loss,
            take_profit=ctx.signal.take_profit,
            risk_reward_ratio=rules.compute_risk_reward(
                ctx.effective_entry_price, ctx.signal.stop_loss, ctx.signal.take_profit
            ),
            configuration_version=self._config.version,
        )

    def _evaluate_locked(self, ctx: RiskDecisionContext) -> RiskDecision:
        from app.domain.risk import CircuitBreakerType

        cfg = self._config
        state = self._state
        triggered: list[TriggeredRule] = []

        is_opening = ctx.signal.action is SignalAction.BUY
        is_exit = (
            ctx.signal.action in (SignalAction.SELL, SignalAction.CLOSE)
            and not ctx.position.is_flat
        )
        entry_price = ctx.effective_entry_price

        requested_capital = (
            ctx.requested_capital
            if ctx.requested_capital is not None
            else cfg.max_per_trade_capital
        )
        if is_opening:
            requested_capital = max(0.0, min(requested_capital, cfg.max_per_trade_capital))
            requested_quantity = requested_capital / entry_price if entry_price > 0 else 0.0
        elif is_exit:
            requested_capital = 0.0
            requested_quantity = ctx.position.quantity
        else:
            requested_capital = 0.0
            requested_quantity = 0.0

        # Step 0: kill switch / emergency stop -- blocks only NEW exposure.
        # Protective exits remain active (RISK_ENGINE.md/task 'Emergency Stop').
        if is_opening and (state.kill_switch.enabled or state.emergency_stop.active):
            rule = _rule(
                "KILL_SWITCH_OR_EMERGENCY_STOP",
                "trading halted: kill switch or emergency stop is active",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )

        # Step 0b: drawdown halt / daily & weekly loss limits -- also only
        # block new exposure; existing positions/exits are unaffected.
        state.loss_limits.roll_if_needed(ctx.as_of)
        if is_opening and state.drawdown.halted:
            rule = _rule(
                "DRAWDOWN_HALT_ACTIVE",
                "maximum drawdown circuit breaker is tripped -- manual reset required",
                RuleSeverity.CRITICAL,
                state.drawdown.halted_reason,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )
        if (
            is_opening
            and cfg.max_daily_loss > 0
            and -state.loss_limits.realized_pnl_today >= cfg.max_daily_loss
        ):
            self._trip_breaker_locked(
                CircuitBreakerType.DAILY_LOSS,
                reason="daily loss limit reached",
                at=ctx.as_of,
                current_value=-state.loss_limits.realized_pnl_today,
                threshold=cfg.max_daily_loss,
            )
            rule = _rule(
                "DAILY_LOSS_LIMIT_REACHED", "maximum daily loss reached", RuleSeverity.CRITICAL
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )
        if (
            is_opening
            and cfg.max_weekly_loss > 0
            and -state.loss_limits.realized_pnl_week >= cfg.max_weekly_loss
        ):
            rule = _rule(
                "WEEKLY_LOSS_LIMIT_REACHED", "maximum weekly loss reached", RuleSeverity.CRITICAL
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )

        # Step 1: Data Quality Gate.
        dq_violations = rules.check_data_quality(ctx, cfg)
        if dq_violations:
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=dq_violations,
                reason="data quality gate failed",
            )

        # Step 1b: spot-only -- never open a short.
        short_violation = rules.check_short_not_allowed(ctx)
        if short_violation:
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[short_violation],
                reason=short_violation.description,
            )

        # HOLD, or SELL/CLOSE with nothing to close: pass-through, no exposure change.
        if not is_opening and not is_exit:
            return RiskDecision(
                timestamp=ctx.as_of,
                market=ctx.market,
                strategy_id=ctx.strategy_id,
                signal_action=ctx.signal.action.value,
                original_signal_id=ctx.signal.signal_id,
                requested_quantity=0.0,
                approved_quantity=0.0,
                requested_capital=0.0,
                approved_capital=0.0,
                risk_score=0.0,
                status=RiskStatus.APPROVED,
                reason="no exposure-changing action requested",
                triggered_rules=(),
                max_allowed_exposure=0.0,
                configuration_version=cfg.version,
            )

        if is_exit:
            return RiskDecision(
                timestamp=ctx.as_of,
                market=ctx.market,
                strategy_id=ctx.strategy_id,
                signal_action=ctx.signal.action.value,
                original_signal_id=ctx.signal.signal_id,
                requested_quantity=requested_quantity,
                approved_quantity=requested_quantity,
                requested_capital=0.0,
                approved_capital=0.0,
                risk_score=0.0,
                status=RiskStatus.APPROVED,
                reason="protective exit approved",
                triggered_rules=(),
                max_allowed_exposure=0.0,
                configuration_version=cfg.version,
            )

        # --- From here on: is_opening (BUY / new entry) only. ---------------

        if cfg.max_total_trading_capital <= 0 or cfg.max_per_trade_capital <= 0:
            rule = _rule(
                "ACCOUNT_LIMITS_NOT_CONFIGURED",
                "no trading capital has been configured",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )

        # Step 3/4: portfolio + single-asset + correlated-group exposure caps.
        portfolio_cap = cfg.max_total_trading_capital * cfg.max_portfolio_exposure_pct
        remaining_portfolio_capacity = max(0.0, portfolio_cap - state.positions.gross_exposure)
        if remaining_portfolio_capacity <= _EPSILON:
            rule = _rule(
                "PORTFOLIO_EXPOSURE_LIMIT_REACHED",
                "portfolio exposure cap reached",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )

        asset_cap = cfg.max_total_trading_capital * cfg.max_single_asset_exposure_pct
        asset_exposure_current = state.positions.exposure_by_asset.get(ctx.market, 0.0)
        remaining_asset_capacity = max(0.0, asset_cap - asset_exposure_current)
        if remaining_asset_capacity <= _EPSILON:
            rule = _rule(
                "SINGLE_ASSET_EXPOSURE_LIMIT_REACHED",
                "single-asset exposure cap reached",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )

        remaining_group_capacity = remaining_asset_capacity
        if ctx.correlated_markets:
            correlated_exposure = asset_exposure_current + sum(
                state.positions.exposure_by_asset.get(m, 0.0)
                for m in ctx.correlated_markets
                if ctx.correlation_scores.get(m, 0.0) >= cfg.correlation_threshold
            )
            group_cap = cfg.max_total_trading_capital * cfg.correlated_group_max_exposure_pct
            remaining_group_capacity = max(0.0, group_cap - correlated_exposure)
            if remaining_group_capacity <= _EPSILON:
                rule = _rule(
                    "CORRELATED_GROUP_EXPOSURE_LIMIT_REACHED",
                    "correlated-asset group exposure cap reached",
                    RuleSeverity.CRITICAL,
                )
                return self._reject(
                    ctx,
                    requested_quantity=requested_quantity,
                    requested_capital=requested_capital,
                    triggered=[rule],
                    reason=rule.description,
                )

        # Step 5: position-count limits.
        if state.positions.total_open_positions >= cfg.max_open_positions:
            rule = _rule(
                "MAX_OPEN_POSITIONS_REACHED",
                "maximum open positions reached",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )
        if (
            state.positions.open_positions_by_asset.get(ctx.market, 0)
            >= cfg.max_positions_per_asset
        ):
            rule = _rule(
                "MAX_POSITIONS_PER_ASSET_REACHED",
                "maximum positions for this asset reached",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )

        # Step 6/7/8: liquidity, spread, slippage, volatility.
        liquidity_violation = rules.check_liquidity(ctx, cfg)
        if liquidity_violation:
            triggered.append(liquidity_violation)
        spread_violation = rules.check_spread(ctx, cfg)
        if spread_violation:
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[spread_violation],
                reason=spread_violation.description,
            )
        slippage_violation = rules.check_slippage(ctx, cfg)
        if slippage_violation:
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[slippage_violation],
                reason=slippage_violation.description,
            )
        volatility_violation = rules.check_volatility(ctx, cfg)
        if volatility_violation:
            triggered.append(volatility_violation)

        # Step 9: circuit breakers (system-wide) block new exposure.
        globally_tripped = [
            state.circuit_breakers.state(bt)
            for bt in _GLOBAL_HALT_BREAKERS
            if state.circuit_breakers.state(bt).tripped
        ]
        if globally_tripped:
            tripped = globally_tripped
            breaker_rules = [
                _rule(
                    f"CIRCUIT_BREAKER_{s.breaker_type.value}",
                    f"{s.breaker_type.value} circuit breaker is tripped",
                    RuleSeverity.CRITICAL,
                    s.reason,
                )
                for s in tripped
            ]
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=breaker_rules,
                reason="one or more circuit breakers are tripped",
            )

        # Step 10: strategy health / loss-streak gate.
        if state.loss_streaks.is_paused(ctx.strategy_id):
            rule = _rule(
                "STRATEGY_PAUSED_LOSS_STREAK",
                "strategy paused after consecutive-loss threshold",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )
        streak = state.loss_streaks.streak(ctx.strategy_id)
        streak_multiplier = 1.0
        if cfg.max_consecutive_losses > 0 and streak >= max(1, cfg.max_consecutive_losses - 1):
            streak_multiplier = cfg.loss_streak_risk_multiplier
            triggered.append(
                _rule(
                    "LOSS_STREAK_RISK_REDUCED",
                    "risk reduced after recent consecutive losses",
                    RuleSeverity.WARNING,
                    f"streak={streak}",
                )
            )

        # Step 11: regime-based and evidence-based risk multipliers.
        r_mult = rules.regime_multiplier(ctx.signal.regime.value, cfg)
        if r_mult <= 0:
            rule = _rule(
                "REGIME_RISK_MULTIPLIER_ZERO",
                f"regime {ctx.signal.regime.value} has a zero risk multiplier",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )
        evidence_mult, evidence_violation = rules.evidence_based_multiplier(ctx, cfg)
        if evidence_violation is not None:
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[evidence_violation],
                reason=evidence_violation.description,
            )

        combined_multiplier = r_mult * evidence_mult * streak_multiplier
        effective_risk_pct = cfg.risk_per_trade_pct * combined_multiplier

        # Step 12: stop-loss / take-profit / risk-reward validation.
        stop_violation = rules.validate_stop_loss(ctx, cfg)
        if stop_violation:
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[stop_violation],
                reason=stop_violation.description,
            )
        tp_violation = rules.validate_take_profit(ctx)
        if tp_violation:
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[tp_violation],
                reason=tp_violation.description,
            )
        rr_violation = rules.check_risk_reward(ctx, cfg)
        if rr_violation:
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rr_violation],
                reason=rr_violation.description,
            )

        # Step 13: order-frequency / cooldown / duplicate-order protection.
        fingerprint = ctx.signal.fingerprint()
        if state.order_frequency.is_duplicate(fingerprint, ctx.as_of, cfg.duplicate_window_seconds):
            rule = _rule(
                "DUPLICATE_SIGNAL",
                "duplicate signal fingerprint within suppression window",
                RuleSeverity.WARNING,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )
        if (
            cfg.max_orders_per_minute
            and state.order_frequency.count_since(ctx.as_of, timedelta(minutes=1))
            >= cfg.max_orders_per_minute
        ):
            rule = _rule(
                "ORDER_FREQUENCY_PER_MINUTE_EXCEEDED",
                "maximum orders per minute exceeded",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )
        if (
            cfg.max_orders_per_hour
            and state.order_frequency.count_since(ctx.as_of, timedelta(hours=1))
            >= cfg.max_orders_per_hour
        ):
            rule = _rule(
                "ORDER_FREQUENCY_PER_HOUR_EXCEEDED",
                "maximum orders per hour exceeded",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )
        if (
            cfg.max_orders_per_day
            and state.order_frequency.count_since(ctx.as_of, timedelta(days=1))
            >= cfg.max_orders_per_day
        ):
            rule = _rule(
                "ORDER_FREQUENCY_PER_DAY_EXCEEDED",
                "maximum orders per day exceeded",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=[rule],
                reason=rule.description,
            )
        if state.order_frequency.last_order_at is not None:
            gap = (ctx.as_of - state.order_frequency.last_order_at).total_seconds()
            if gap < cfg.min_seconds_between_orders:
                rule = _rule(
                    "MIN_ORDER_INTERVAL_NOT_MET",
                    "minimum time between orders not met",
                    RuleSeverity.CRITICAL,
                    f"gap={gap:.1f}s",
                )
                return self._reject(
                    ctx,
                    requested_quantity=requested_quantity,
                    requested_capital=requested_capital,
                    triggered=[rule],
                    reason=rule.description,
                )

        for table, seconds_cfg, rule_id, label in (
            (
                state.cooldown.last_entry_at,
                cfg.cooldown_seconds_after_entry,
                "COOLDOWN_AFTER_ENTRY",
                "entry",
            ),
            (
                state.cooldown.last_exit_at,
                cfg.cooldown_seconds_after_exit,
                "COOLDOWN_AFTER_EXIT",
                "exit",
            ),
            (
                state.cooldown.last_loss_at,
                cfg.cooldown_seconds_after_loss,
                "COOLDOWN_AFTER_LOSS",
                "loss",
            ),
            (
                state.cooldown.last_stop_loss_at,
                cfg.cooldown_seconds_after_stop_loss,
                "COOLDOWN_AFTER_STOP_LOSS",
                "stop-loss",
            ),
        ):
            since = state.cooldown.seconds_since(table, ctx.market, ctx.as_of)
            if since is not None and seconds_cfg > 0 and since < seconds_cfg:
                rule = _rule(
                    rule_id,
                    f"cooldown active after {label}",
                    RuleSeverity.CRITICAL,
                    f"elapsed={since:.1f}s < required={seconds_cfg:.1f}s",
                )
                return self._reject(
                    ctx,
                    requested_quantity=requested_quantity,
                    requested_capital=requested_capital,
                    triggered=[rule],
                    reason=rule.description,
                )

        # Step 14: position size calculation -- the safest valid size wins.
        remaining_exposure_capacity = min(
            remaining_portfolio_capacity, remaining_asset_capacity, remaining_group_capacity
        )
        available_capital = min(
            state.capital.available(),
            cfg.max_per_trade_capital,
            requested_capital,
            remaining_exposure_capacity,
        )
        sizing_inputs = position_sizing.SizingInputs(
            entry_price=entry_price,
            stop_loss=ctx.signal.stop_loss,
            available_capital=max(0.0, available_capital),
            max_per_trade_capital=cfg.max_per_trade_capital,
            max_position_notional=cfg.max_position_size,
            risk_per_trade_pct=max(0.0, effective_risk_pct),
            atr=ctx.atr,
            atr_multiplier=cfg.atr_stop_multiplier,
            volatility_target_atr_pct=cfg.volatility_target_atr_pct,
            atr_pct=ctx.atr_pct,
            confidence=ctx.signal.strength.model_confidence,
            min_confidence_multiplier=cfg.min_confidence_size_multiplier,
            recent_volume=ctx.recent_volume,
            max_pct_of_recent_volume=cfg.max_pct_of_recent_volume,
            remaining_exposure_capacity=remaining_exposure_capacity,
        )
        sizing_result = position_sizing.select_position_size(sizing_inputs)
        approved_quantity = max(0.0, min(sizing_result.quantity, requested_quantity))
        approved_capital = approved_quantity * entry_price

        if approved_quantity <= _EPSILON:
            rule = _rule(
                "POSITION_SIZE_REDUCED_TO_ZERO",
                "risk constraints reduced position size to zero",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=triggered + [rule],
                reason=rule.description,
            )

        # Step 15: atomic capital reservation -- the linchpin of the
        # concurrency guarantee (see module docstring).
        reservation_id = state.capital.try_reserve(approved_capital)
        if reservation_id is None:
            rule = _rule(
                "CAPITAL_RESERVATION_FAILED",
                "insufficient available capital at reservation time",
                RuleSeverity.CRITICAL,
            )
            return self._reject(
                ctx,
                requested_quantity=requested_quantity,
                requested_capital=requested_capital,
                triggered=triggered + [rule],
                reason=rule.description,
            )

        state.positions.add_exposure(
            market=ctx.market, strategy_id=ctx.strategy_id, amount=approved_capital
        )
        state.order_frequency.record_order(fingerprint, ctx.as_of)
        state.cooldown.record_entry(ctx.market, ctx.as_of)

        status = (
            RiskStatus.APPROVED
            if approved_quantity >= requested_quantity - _EPSILON
            else RiskStatus.REDUCED
        )
        rr = rules.compute_risk_reward(entry_price, ctx.signal.stop_loss, ctx.signal.take_profit)
        expected_loss = (
            abs(entry_price - ctx.signal.stop_loss) * approved_quantity
            if ctx.signal.stop_loss is not None
            else None
        )
        expected_gain = (
            abs(ctx.signal.take_profit - entry_price) * approved_quantity
            if ctx.signal.take_profit is not None
            else None
        )
        risk_score = (
            min(1.0, max(0.0, 1.0 - combined_multiplier)) if combined_multiplier < 1.0 else 0.0
        )

        return RiskDecision(
            timestamp=ctx.as_of,
            market=ctx.market,
            strategy_id=ctx.strategy_id,
            signal_action=ctx.signal.action.value,
            original_signal_id=ctx.signal.signal_id,
            requested_quantity=requested_quantity,
            approved_quantity=approved_quantity,
            requested_capital=requested_capital,
            approved_capital=approved_capital,
            risk_score=risk_score,
            status=status,
            reason=(
                "approved within risk limits"
                if status is RiskStatus.APPROVED
                else "position size reduced by risk limits"
            ),
            triggered_rules=tuple(triggered),
            max_allowed_exposure=remaining_exposure_capacity,
            stop_loss=ctx.signal.stop_loss,
            take_profit=ctx.signal.take_profit,
            risk_reward_ratio=rr,
            expected_loss=expected_loss,
            expected_gain=expected_gain,
            sizing_method=sizing_result.method,
            configuration_version=cfg.version,
            metadata={"reservation_id": reservation_id},
        )
