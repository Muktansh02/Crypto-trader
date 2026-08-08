from __future__ import annotations

from datetime import timedelta

from app.ai_advisory.config import AnalysisMode, LLMAdvisoryConfig
from app.ai_advisory.evidence import EvidenceFreshness, StrategySignalEvidence
from app.ai_advisory.triggers import TriggerEvaluator, TriggerEvent
from app.domain.signal import MarketRegime, SignalAction
from tests.fixtures.sample_evidence import AS_OF, sample_evidence


def _config(**overrides: object) -> LLMAdvisoryConfig:
    return LLMAdvisoryConfig(**overrides)  # type: ignore[arg-type]


def _weak_signal() -> StrategySignalEvidence:
    return StrategySignalEvidence(
        strategy_id="a",
        strategy_version="v1",
        action=SignalAction.HOLD,
        strength=0.1,
        confidence=0.1,
        reason="x",
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )


def test_no_trigger_on_unremarkable_evidence_after_periodic_consumed() -> None:
    config = _config(periodic_deep_analysis_interval_seconds=3600.0)
    evaluator = TriggerEvaluator(config)
    weak = _weak_signal()
    first = evaluator.evaluate(sample_evidence(strategy_signals=(weak,)))
    assert first.should_call is True  # first observation is always periodic-due

    second = evaluator.evaluate(
        sample_evidence(as_of=AS_OF + timedelta(seconds=5), strategy_signals=(weak,))
    )
    assert second.should_call is False


def test_strong_signal_triggers_trade_setup() -> None:
    evaluator = TriggerEvaluator(_config())
    strong = StrategySignalEvidence(
        strategy_id="trend-following",
        strategy_version="v1",
        action=SignalAction.BUY,
        strength=0.9,
        confidence=0.9,
        reason="x",
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )
    decision = evaluator.evaluate(sample_evidence(strategy_signals=(strong,)))
    assert decision.should_call is True
    assert decision.mode is AnalysisMode.TRADE_SETUP
    assert TriggerEvent.STRONG_SIGNAL in decision.events


def test_signal_conflict_triggers_trade_setup() -> None:
    evaluator = TriggerEvaluator(_config())
    buy = StrategySignalEvidence(
        strategy_id="a",
        strategy_version="v1",
        action=SignalAction.BUY,
        strength=0.3,
        confidence=0.3,
        reason="x",
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )
    sell = StrategySignalEvidence(
        strategy_id="b",
        strategy_version="v1",
        action=SignalAction.SELL,
        strength=0.3,
        confidence=0.3,
        reason="x",
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )
    decision = evaluator.evaluate(sample_evidence(strategy_signals=(buy, sell)))
    assert TriggerEvent.SIGNAL_CONFLICT in decision.events
    assert decision.mode is AnalysisMode.TRADE_SETUP


def test_regime_change_triggers_trade_setup_on_second_call() -> None:
    evaluator = TriggerEvaluator(_config())
    weak_signal = StrategySignalEvidence(
        strategy_id="a",
        strategy_version="v1",
        action=SignalAction.HOLD,
        strength=0.1,
        confidence=0.1,
        reason="x",
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )
    evaluator.evaluate(
        sample_evidence(strategy_signals=(weak_signal,), regime=MarketRegime.SIDEWAYS)
    )
    decision = evaluator.evaluate(
        sample_evidence(
            as_of=AS_OF + timedelta(seconds=10),
            strategy_signals=(weak_signal,),
            regime=MarketRegime.TRENDING_UP,
        )
    )
    assert TriggerEvent.REGIME_CHANGE in decision.events
    assert decision.mode is AnalysisMode.TRADE_SETUP


def test_realtime_light_respects_cooldown() -> None:
    config = _config(
        min_seconds_between_calls_per_market=30.0,
        price_move_trigger_pct=1.0,
        periodic_deep_analysis_interval_seconds=1e9,
    )
    evaluator = TriggerEvaluator(config)
    weak_signal = StrategySignalEvidence(
        strategy_id="a",
        strategy_version="v1",
        action=SignalAction.HOLD,
        strength=0.1,
        confidence=0.1,
        reason="x",
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )
    evaluator.evaluate(sample_evidence(strategy_signals=(weak_signal,), current_price=100.0))

    moved = evaluator.evaluate(
        sample_evidence(
            as_of=AS_OF + timedelta(seconds=5),
            strategy_signals=(weak_signal,),
            current_price=103.0,
        )
    )
    assert TriggerEvent.LARGE_PRICE_MOVE in moved.events
    assert moved.should_call is False  # cooldown still active for realtime-light
    assert moved.reason == "cooldown active for realtime-light analysis"


def test_no_call_on_every_tick_by_default() -> None:
    """The task's central cost-control requirement: unremarkable, repeated
    evidence must not trigger a call every time."""
    config = _config(periodic_deep_analysis_interval_seconds=1e9)
    evaluator = TriggerEvaluator(config)
    weak_signal = StrategySignalEvidence(
        strategy_id="a",
        strategy_version="v1",
        action=SignalAction.HOLD,
        strength=0.05,
        confidence=0.05,
        reason="x",
        freshness=EvidenceFreshness(timestamp=AS_OF, source="x", max_age_seconds=60),
    )
    evaluator.evaluate(sample_evidence(strategy_signals=(weak_signal,)))  # first call: periodic-due
    calls = [
        evaluator.evaluate(
            sample_evidence(as_of=AS_OF + timedelta(seconds=i), strategy_signals=(weak_signal,))
        ).should_call
        for i in range(1, 20)
    ]
    assert not any(calls)
