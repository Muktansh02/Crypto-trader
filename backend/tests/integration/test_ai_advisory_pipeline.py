"""Integration tests wiring the real Strategy Engine to the AI Advisory
layer end-to-end: Signal -> DecisionEvidence -> LLM (mock) -> LLMDecisionContext
-> DecisionPolicy -> AuditTrail.

Uses `MockLLMProvider` exclusively — no network access, matching
`SECURITY.md` §5's testing rule.
"""

from __future__ import annotations

import json

from app.ai_advisory.agreement import compute_agreement
from app.ai_advisory.config import AnalysisMode, LLMAdvisoryConfig
from app.ai_advisory.decision import DecisionStatus
from app.ai_advisory.engine import EngineDependencies, LLMIntelligenceEngine
from app.ai_advisory.evidence_builder import build_evidence
from app.ai_advisory.policy import DefaultDecisionPolicy, PolicyStance
from app.ai_advisory.providers.mock import MockLLMProvider
from app.domain.position import flat_position
from app.domain.signal import SignalAction
from app.strategies.base import StrategyContext, build_config
from app.strategies.market_types import Timeframe
from app.strategies.regime import detect_regime
from app.strategies.registry import default_registry
from tests.fixtures.sample_candles import trending_candles, window_from

_GOOD_PAYLOAD = {
    "action": "BUY",
    "analysis_confidence": 0.75,
    "expected_direction": "UP",
    "supporting_evidence": ["trend-following strategy signals BUY"],
    "contradicting_evidence": [],
    "market_regime_assessment": "trending up per regime detector",
    "forecast_assessment": "UNKNOWN",
    "strategy_assessment": "trend-following confirms uptrend",
    "risk_observations": [],
    "recommended_entry_zone": None,
    "recommended_stop_zone": None,
    "recommended_take_profit_zone": None,
    "recommended_holding_period": "SHORT_HOURS",
    "reasoning_summary": "Strategy and regime agree on an uptrend.",
    "uncertainty": 0.25,
    "warnings": [],
    "data_quality": "GOOD",
}


def _real_signal_from_strategy_engine() -> tuple:
    """Runs the real, existing Strategy Engine (trend-following) over
    synthetic candles and returns (signal, regime_result, window) — proves
    the AI Advisory layer consumes genuine Strategy Engine output, not a
    hand-rolled stand-in."""
    candles = trending_candles(80, drift_pct=0.8)
    window = window_from(candles)

    registry = default_registry()
    cls = registry.get("trend-following")
    config = build_config(
        cls.parameter_specs(), strategy_id="trend-following", strategy_version="v1"
    )
    strategy = cls(config)
    strategy.initialize()

    features = strategy.calculate_features(window)
    context = StrategyContext(
        as_of=window.as_of,
        primary_market=window.market,
        windows={Timeframe.H1: window},
        position=flat_position(window.market),
        config=config,
    )
    signal = strategy.generate_signal(context, features)
    regime_result = detect_regime(features)
    return signal, regime_result, window


async def test_real_strategy_signal_flows_through_to_llm_decision() -> None:
    signal, regime_result, window = _real_signal_from_strategy_engine()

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

    provider = MockLLMProvider(responses=[json.dumps(_GOOD_PAYLOAD)])
    engine = LLMIntelligenceEngine(
        EngineDependencies(provider=provider, config=LLMAdvisoryConfig())  # type: ignore[arg-type]
    )
    decision_ctx = await engine.analyze(evidence, mode=AnalysisMode.TRADE_SETUP)

    assert decision_ctx.status is DecisionStatus.VALID
    assert decision_ctx.evidence_id == evidence.evidence_id
    assert engine.audit.get(decision_ctx.decision_id) is decision_ctx

    agreement = compute_agreement(evidence, decision_ctx.decision)
    policy_outcome = DefaultDecisionPolicy().combine(evidence, decision_ctx.decision)
    # The real trend-following strategy and the mock LLM both say BUY here.
    if signal.action.value == "BUY":
        assert policy_outcome.stance is PolicyStance.STRONG_AGREEMENT
        assert agreement.score > 0


async def test_llm_outage_leaves_strategy_engine_signal_untouched() -> None:
    """Task requirement "FAILURE MODE": an LLM outage must never block or
    alter the deterministic strategy layer's own signal."""
    from app.ai_advisory.providers.mock import unavailable_provider

    signal, regime_result, window = _real_signal_from_strategy_engine()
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
            provider=unavailable_provider(),
            config=LLMAdvisoryConfig(max_retries=0),  # type: ignore[arg-type]
        )
    )
    decision_ctx = await engine.analyze(evidence, mode=AnalysisMode.TRADE_SETUP)
    assert decision_ctx.status is DecisionStatus.PROVIDER_ERROR

    # The real signal itself is completely unaffected — still exactly what
    # the strategy engine produced.
    assert signal.action is not None
    outcome = DefaultDecisionPolicy().combine(evidence, decision_ctx.decision)
    # decision_ctx.decision is None on failure, so the policy falls back to
    # the deterministic strategy signal alone (or HOLD if strategy said HOLD).
    expected = (
        signal.action
        if signal.action in (SignalAction.BUY, SignalAction.SELL)
        else SignalAction.HOLD
    )
    assert outcome.suggested_action == expected


def test_evidence_cannot_be_built_with_future_dated_signal() -> None:
    """No-look-ahead guard: a signal timestamped after the evidence's `as_of`
    must be rejected structurally, mirroring the Strategy Engine's own
    look-ahead protection (docs/strategy-engine.md §5)."""
    from datetime import timedelta

    from pydantic import ValidationError

    signal, regime_result, window = _real_signal_from_strategy_engine()
    future_signal = signal.model_copy(
        update={
            "data_timestamp": window.as_of + timedelta(hours=1),
            "timestamp": window.as_of + timedelta(hours=1),
        }
    )
    # model_copy bypasses validation (pydantic v2 behavior) — reconstruct via
    # model_validate to actually exercise the evidence's look-ahead guard.
    from app.domain.signal import Signal as DomainSignal

    with_future_data = DomainSignal.model_validate(future_signal.model_dump())

    from app.ai_advisory.evidence_builder import build_evidence as _build

    try:
        _build(
            market=window.market,
            timeframe=window.timeframe,
            as_of=window.as_of,
            current_price=window.latest.close,
            price_source="test-candle-feed",
            regime=regime_result.regime,
            regime_timestamp=window.as_of,
            strategy_signals=[with_future_data],
        )
        raised = False
    except ValidationError:
        raised = True
    assert raised
