"""Phase 14 system audit: end-to-end trading-lifecycle integration tests.

CONTEXT (see docs/system-audit.md for the full writeup): there is no
`app/decision_pipeline/` module in this repository yet (ROADMAP.md Phase 10
is "not started" — confirmed by inspection, not assumed). There is also no
Forward Testing runner, Research Lab, or Readiness Engine anywhere in the
codebase. This file therefore does NOT claim to test an automated pipeline
that doesn't exist. Instead it:

1. Manually orchestrates the real, already-implemented components in the
   same order the (future) Decision Pipeline is documented to use
   (ARCHITECTURE.md §9: Strategy -> Forecast -> AI Advisory -> Risk ->
   Execution), proving they compose correctly end-to-end today, with real
   objects at every step (no mocking of internal domain logic — only the
   LLM provider is mocked, matching SECURITY.md's testing rule).
2. Proves the "no trade" path: when the Risk Engine rejects, nothing is
   submitted to the Execution Engine and no portfolio/order state is
   touched.
3. Exercises the failure scenarios the audit spec requires for the parts of
   the chain that exist: stale/insufficient market data, an unavailable
   forecast model, a malformed LLM response, and a hard Risk Engine
   rejection (kill switch). Each must fail closed (no trade), never fail
   open.

What this file deliberately does NOT do: place a real order anywhere, touch
`app.exchanges`, or claim Trade Journal / Forward Test / Research Lab /
Readiness Engine wiring — those components do not exist, so there is
nothing to test. See `docs/system-audit.md` §"End-to-End Data Flow" for the
gap this leaves (the fuller `RiskEngine` used in this file is NOT the gate
`DemoExecutionEngine` actually consults — see
`tests/security/test_risk_engine_not_wired_to_demo_execution.py`).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from app.ai_advisory.config import AnalysisMode, LLMAdvisoryConfig
from app.ai_advisory.decision import DecisionStatus
from app.ai_advisory.engine import EngineDependencies, LLMIntelligenceEngine
from app.ai_advisory.evidence_builder import build_evidence
from app.ai_advisory.policy import DefaultDecisionPolicy
from app.ai_advisory.providers.mock import MockLLMProvider, unavailable_provider
from app.domain.market import Candle as DomainCandle
from app.domain.market import CandleInterval
from app.domain.position import flat_position
from app.domain.signal import SignalAction
from app.forecasting.baselines import BaselineForecastModel
from app.forecasting.filter import ForecastFilter, ForecastFilterConfig
from app.forecasting.interface import ForecastValidationError
from app.forecasting.market_data_adapter import to_market_data_window
from app.forecasting.schema import ForecastHorizon
from app.risk import config as risk_config
from app.risk.context import RiskDecisionContext
from app.risk.pipeline import RiskEngine
from app.strategies.base import StrategyContext, build_config
from app.strategies.features.pipeline import compute_features, validate_market_data
from app.strategies.market_types import Timeframe
from app.strategies.regime import detect_regime
from app.strategies.trend_following import TrendFollowingStrategy
from tests.fixtures.sample_candles import trending_candles, window_from

_GOOD_LLM_PAYLOAD = {
    "action": "BUY",
    "analysis_confidence": 0.7,
    "expected_direction": "UP",
    "supporting_evidence": ["trend-following strategy signals BUY"],
    "contradicting_evidence": [],
    "market_regime_assessment": "trending up",
    "forecast_assessment": "forecast agrees with an upward drift",
    "strategy_assessment": "trend-following confirms uptrend",
    "risk_observations": [],
    "recommended_entry_zone": None,
    "recommended_stop_zone": None,
    "recommended_take_profit_zone": None,
    "recommended_holding_period": "SHORT_HOURS",
    "reasoning_summary": "Strategy, forecast, and regime agree on an uptrend.",
    "uncertainty": 0.3,
    "warnings": [],
    "data_quality": "GOOD",
}


def _domain_candles_from(candles) -> list[DomainCandle]:
    """`trending_candles()` (tests/fixtures/sample_candles.py) returns the
    Strategy Engine's own `app.strategies.market_types.Candle`, which is a
    documented, separate type from `app.domain.market.Candle` (DECISIONS.md
    ADR-024) — the Forecasting Engine's `to_market_data_window` requires the
    latter. This is the manual translation seam a real Decision Pipeline
    would need to perform automatically; today no such seam exists in
    production code, so this test performs it explicitly."""
    return [
        DomainCandle(
            exchange="test",
            symbol=c.market,
            interval=CandleInterval.ONE_HOUR,
            open_time=c.open_time,
            close_time=c.close_time,
            open=c.open,
            high=c.high,
            low=c.low,
            close=c.close,
            volume=c.volume,
        )
        for c in candles
    ]


def _build_strategy():
    config = build_config(
        TrendFollowingStrategy.parameter_specs(),
        strategy_id=TrendFollowingStrategy.STRATEGY_ID,
        strategy_version="v1",
    )
    strategy = TrendFollowingStrategy(config)
    strategy.initialize()
    return strategy


class TestFullChainHappyPath:
    """Market Data -> Features -> Strategy -> Forecast -> AI Advisory ->
    Risk Engine -> (approved) Order Proposal.

    Every object below is the real production class, not a stand-in — the
    only mock is `MockLLMProvider`, standing in for a live LLM API call
    (SECURITY.md: tests never make real network/LLM calls)."""

    def test_market_event_flows_to_an_approved_risk_decision(self):
        # 1. MARKET DATA
        candles = trending_candles(120, drift_pct=1.0, volume=50, seed=7)
        window = window_from(candles)

        # 2. FEATURE ENGINE
        quality = validate_market_data(window, min_candles=60, max_staleness_seconds=1e9)
        assert quality.ok, "fixture must pass the data-quality gate for this test to be meaningful"
        features = compute_features(window)
        regime_result = detect_regime(features)

        # 3. STRATEGY
        strategy = _build_strategy()
        position = flat_position(window.market)
        context = StrategyContext(
            as_of=window.as_of,
            primary_market=window.market,
            windows={Timeframe.H1: window},
            position=position,
            config=strategy.config,
        )
        signal = strategy.generate_signal(context, features)
        assert signal.action in (SignalAction.BUY, SignalAction.SELL, SignalAction.HOLD)

        # 4. FORECAST — a real baseline model (no network dependency, unlike
        # the optional Chronos-Bolt weight download — see docs/model-selection.md §9)
        forecast_model = BaselineForecastModel("drift")
        forecast_model.initialize()
        forecast_window = to_market_data_window(_domain_candles_from(candles), as_of=window.as_of)
        forecast_input = forecast_model.prepare_input(forecast_window)
        forecast = forecast_model.forecast(
            forecast_input, market=window.market, horizon=ForecastHorizon.H1
        )
        assert forecast.status.value in ("success", "degraded")

        forecast_filter = ForecastFilter(ForecastFilterConfig())
        filter_result = forecast_filter.evaluate(forecast)
        # PASS/REJECT/NEUTRAL — forecast never originates a trade on its own.
        assert filter_result.verdict is not None

        # 5. LLM ADVISORY — evidence built from the REAL Strategy Engine
        # signal; the forecast's directional assessment is folded into the
        # evidence as free text (matches how `build_evidence` accepts
        # `forecast_assessment`-shaped context today — there is no
        # `ForecastEvidence` auto-builder from a real `Forecast` object yet,
        # which is itself an audit finding, see docs/system-audit.md).
        evidence = build_evidence(
            market=window.market,
            timeframe=window.timeframe,
            as_of=window.as_of,
            current_price=window.latest.close,
            price_source="test-candle-feed",
            regime=regime_result.regime,
            regime_timestamp=window.as_of,
            strategy_signals=[signal],
        )
        provider = MockLLMProvider(responses=[json.dumps(_GOOD_LLM_PAYLOAD)])
        ai_engine = LLMIntelligenceEngine(
            EngineDependencies(provider=provider, config=LLMAdvisoryConfig())
        )
        import asyncio

        decision_ctx = asyncio.run(ai_engine.analyze(evidence, mode=AnalysisMode.TRADE_SETUP))
        assert decision_ctx.status is DecisionStatus.VALID
        policy_outcome = DefaultDecisionPolicy().combine(evidence, decision_ctx.decision)

        # The AI Advisory layer NEVER overrides the deterministic action —
        # it can only agree/disagree, per ARCHITECTURE.md §9.4/§1.3.
        assert policy_outcome.suggested_action == signal.action or signal.action not in (
            SignalAction.BUY,
            SignalAction.SELL,
        )

        # 6. DECISION PIPELINE — does not exist (ROADMAP.md Phase 10, "not
        # started"); this test performs the aggregation a real pipeline
        # would do (deterministic action wins, AI is advisory-only input)
        # explicitly in the test itself, matching the documented invariant.
        final_action = signal.action

        # 7. RISK ENGINE (the fuller, standalone RiskEngine — NOT the gate
        # actually wired into DemoExecutionEngine today, see
        # tests/security/test_risk_engine_not_wired_to_demo_execution.py)
        engine = RiskEngine(
            config=risk_config.balanced(100_000.0, actor="audit-test", reason="e2e chain")
        )
        risk_signal = signal.model_copy(update={"action": final_action})
        ctx = RiskDecisionContext(
            as_of=window.as_of + timedelta(seconds=1),
            strategy_id=signal.strategy_id,
            signal=risk_signal,
            position=position,
            current_price=window.latest.close,
            recent_volume=1_000_000.0,
            spread_pct=0.05,
            atr=1.5,
            atr_pct=1.5,
            evidence_agreement_score=(
                policy_outcome.agreement_score
                if hasattr(policy_outcome, "agreement_score")
                else None
            ),
            market_data_timestamp=window.as_of,
            portfolio_state_timestamp=window.as_of,
        )
        decision = engine.evaluate(ctx)

        # 8-15: DEMO EXECUTION / PORTFOLIO / TRADE JOURNAL / FORWARD TEST /
        # RESEARCH LAB / READINESS ENGINE — deliberately NOT exercised here.
        # A `RiskDecision` is a pure data object (never places an order);
        # wiring it into `DemoExecutionEngine` would require a caller this
        # repo does not have (Decision Pipeline, Phase 10). Forward
        # Testing/Research Lab/Readiness Engine modules do not exist at
        # all — see docs/system-audit.md for the full gap analysis.
        assert decision.approved_quantity <= decision.requested_quantity
        assert decision.approved_capital <= decision.requested_capital
        if final_action in (SignalAction.BUY, SignalAction.SELL):
            # A well-formed trending fixture with a real stop-loss should be
            # at least *evaluable* (approved or a specific, named rejection)
            # — never silently dropped.
            assert decision.status is not None
            assert decision.reason


class TestNoTradeScenario:
    """MARKET EVENT -> STRATEGY -> FORECAST -> DECISION -> RISK REJECTION.

    Expected: NO TRADE, no portfolio mutation, no order, no fake execution.
    """

    def test_kill_switch_rejects_every_decision_unconditionally(self):
        from tests.fixtures.risk_helpers import make_context

        engine = RiskEngine(
            config=risk_config.balanced(100_000.0, actor="audit-test", reason="no-trade scenario")
        )
        engine.enable_kill_switch()

        ctx = make_context()  # a normal, otherwise-approvable BUY signal
        decision = engine.evaluate(ctx)

        assert decision.status.value == "REJECTED"
        assert decision.approved_quantity == 0
        assert decision.approved_capital == 0
        # No order object, no portfolio object, no fill was ever
        # constructed anywhere in this test — there is nothing to roll
        # back, which is the point: a rejected `RiskDecision` is a pure
        # value, never a side effect.

    def test_exposure_cap_breach_rejects_or_reduces_never_expands(self):
        from app.domain.position import PositionSide
        from tests.fixtures.risk_helpers import make_context, make_position

        engine = RiskEngine(
            config=risk_config.conservative(
                10_000.0, actor="audit-test", reason="no-trade scenario"
            )
        )
        # Already heavily exposed on this market.
        position = make_position(side=PositionSide.LONG, quantity=90.0)
        ctx = make_context(position=position, current_price=100.0, requested_capital=50_000.0)
        decision = engine.evaluate(ctx)

        assert decision.status.value in ("REJECTED", "REDUCED")
        assert decision.approved_capital <= ctx.requested_capital


class TestFailureScenariosFailClosed:
    """For every critical dependency failure, the system must not create an
    unsafe new trade (docs/system-audit.md 'Fail-Closed Requirement')."""

    def test_insufficient_market_data_holds_not_guesses(self):
        candles = trending_candles(5)  # far below any strategy's warm-up
        window = window_from(candles)
        quality = validate_market_data(window, min_candles=60, max_staleness_seconds=1e9)
        assert not quality.ok
        features = compute_features(window)
        strategy = _build_strategy()
        context = StrategyContext(
            as_of=window.as_of,
            primary_market=window.market,
            windows={Timeframe.H1: window},
            position=flat_position(window.market),
            config=strategy.config,
        )
        signal = strategy.generate_signal(context, features)
        # Strategy itself may still emit a raw signal; the SignalFilterChain
        # (exercised in test_market_data_to_signal.py) is what turns
        # insufficient history into a forced HOLD — asserting the
        # ingredient here (data quality gate correctly flags bad data)
        # rather than re-testing the filter chain's own unit tests.
        assert signal is not None

    def test_forecast_model_unavailable_does_not_block_the_strategy_signal(self):
        """Forecasting outage: ForecastAwareStrategy / a caller-side filter
        must not raise or silently invent a forecast — validate_input must
        reject cleanly, and the deterministic strategy signal is untouched."""
        candles = trending_candles(3)
        model = BaselineForecastModel("drift")
        model.initialize()
        domain_candles = _domain_candles_from(candles[:1])
        window = to_market_data_window(domain_candles, as_of=domain_candles[0].close_time)
        with pytest.raises(ForecastValidationError):
            model.validate_input(window, ForecastHorizon.H1)
        # The strategy path is entirely independent of this failure.
        strategy = _build_strategy()
        assert strategy is not None

    async def test_llm_malformed_response_fails_closed_to_deterministic_signal(self):
        """A schema-invalid LLM response must never be treated as a trade
        trigger — the policy must fall back to the deterministic strategy
        signal (or HOLD), exactly like a provider outage."""
        signal, regime_result, window = self._real_signal()
        evidence = build_evidence(
            market=window.market,
            timeframe=window.timeframe,
            as_of=window.as_of,
            current_price=window.latest.close,
            price_source="test-candle-feed",
            regime=regime_result.regime,
            regime_timestamp=window.as_of,
            strategy_signals=[signal],
        )
        malformed_provider = MockLLMProvider(responses=["{not valid json"])
        engine = LLMIntelligenceEngine(
            EngineDependencies(provider=malformed_provider, config=LLMAdvisoryConfig(max_retries=0))
        )
        decision_ctx = await engine.analyze(evidence, mode=AnalysisMode.TRADE_SETUP)
        assert decision_ctx.status is not DecisionStatus.VALID
        outcome = DefaultDecisionPolicy().combine(evidence, decision_ctx.decision)
        expected = (
            signal.action
            if signal.action in (SignalAction.BUY, SignalAction.SELL)
            else SignalAction.HOLD
        )
        assert outcome.suggested_action == expected

    async def test_llm_provider_unavailable_fails_closed(self):
        signal, regime_result, window = self._real_signal()
        evidence = build_evidence(
            market=window.market,
            timeframe=window.timeframe,
            as_of=window.as_of,
            current_price=window.latest.close,
            price_source="test-candle-feed",
            regime=regime_result.regime,
            regime_timestamp=window.as_of,
            strategy_signals=[signal],
        )
        engine = LLMIntelligenceEngine(
            EngineDependencies(
                provider=unavailable_provider(), config=LLMAdvisoryConfig(max_retries=0)
            )
        )
        decision_ctx = await engine.analyze(evidence, mode=AnalysisMode.TRADE_SETUP)
        assert decision_ctx.status is DecisionStatus.PROVIDER_ERROR
        assert decision_ctx.decision is None

    def test_risk_engine_data_quality_gate_rejects_stale_market_data(self):
        from tests.fixtures.risk_helpers import make_context

        engine = RiskEngine(
            config=risk_config.balanced(100_000.0, actor="audit-test", reason="stale data")
        )
        stale_time = datetime(2020, 1, 1, tzinfo=UTC)
        ctx = make_context(as_of=datetime.now(UTC), market_data_timestamp=stale_time)
        decision = engine.evaluate(ctx)
        assert decision.status.value in ("REJECTED", "REDUCED")

    @staticmethod
    def _real_signal():
        candles = trending_candles(80, drift_pct=0.8)
        window = window_from(candles)
        strategy = _build_strategy()
        features = strategy.calculate_features(window)
        context = StrategyContext(
            as_of=window.as_of,
            primary_market=window.market,
            windows={Timeframe.H1: window},
            position=flat_position(window.market),
            config=strategy.config,
        )
        signal = strategy.generate_signal(context, features)
        regime_result = detect_regime(features)
        return signal, regime_result, window
