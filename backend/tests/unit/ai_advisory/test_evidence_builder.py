from __future__ import annotations

from app.ai_advisory.evidence import DataQualityStatus
from app.ai_advisory.evidence_builder import build_evidence, signals_to_evidence
from app.domain.signal import MarketRegime
from app.strategies.market_types import Timeframe
from tests.fixtures.sample_evidence import AS_OF, sample_domain_signal


def test_build_evidence_reshapes_real_signals_without_reevaluating() -> None:
    signal = sample_domain_signal()
    evidence = build_evidence(
        market="BTCINR",
        timeframe=Timeframe.H1,
        as_of=AS_OF,
        current_price=100.0,
        price_source="test-feed",
        regime=MarketRegime.TRENDING_UP,
        regime_timestamp=AS_OF,
        strategy_signals=[signal],
    )
    assert len(evidence.strategy_signals) == 1
    ev_signal = evidence.strategy_signals[0]
    assert ev_signal.strategy_id == signal.strategy_id
    assert ev_signal.action == signal.action
    assert ev_signal.strength == signal.strength.strength
    assert ev_signal.confidence == signal.strength.model_confidence
    assert ev_signal.reason == signal.reason


def test_build_evidence_marks_insufficient_when_no_signals() -> None:
    evidence = build_evidence(
        market="BTCINR",
        timeframe=Timeframe.H1,
        as_of=AS_OF,
        current_price=100.0,
        price_source="test-feed",
        regime=MarketRegime.UNKNOWN,
        regime_timestamp=AS_OF,
        strategy_signals=[],
    )
    assert evidence.data_quality is DataQualityStatus.INSUFFICIENT
    assert "no strategy signals supplied" in evidence.data_quality_notes


def test_build_evidence_defaults_portfolio_and_risk_context_conservatively() -> None:
    """ROADMAP.md Phase 5/13 don't exist yet — defaults must be safe, not
    permissive (kill switch reported active, zero max position fraction)."""
    evidence = build_evidence(
        market="BTCINR",
        timeframe=Timeframe.H1,
        as_of=AS_OF,
        current_price=100.0,
        price_source="test-feed",
        regime=MarketRegime.UNKNOWN,
        regime_timestamp=AS_OF,
        strategy_signals=[sample_domain_signal()],
    )
    assert evidence.risk_context.kill_switch_active is True
    assert evidence.risk_context.max_position_fraction == 0.0
    assert evidence.portfolio.current_exposure_fraction == 0.0


def test_signals_to_evidence_preserves_order() -> None:
    signals = [
        sample_domain_signal(strategy_id="trend-following"),
        sample_domain_signal(strategy_id="momentum"),
    ]
    out = signals_to_evidence(signals, as_of=AS_OF)
    assert [s.strategy_id for s in out] == ["trend-following", "momentum"]
