from __future__ import annotations

from app.ai_advisory.config import AnalysisMode
from app.ai_advisory.prompts import build_decision_prompt, build_post_trade_prompt
from tests.fixtures.sample_evidence import sample_evidence


def test_decision_prompt_has_versioned_identity() -> None:
    built = build_decision_prompt(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert built.prompt_version == "decision-analysis-v1"
    assert built.schema_name == "decision-analysis-v1"


def test_decision_prompt_separates_system_and_user_sections() -> None:
    """PROMPT ARCHITECTURE: system prompt (rules) and user prompt
    (evidence/task/schema) are distinct strings, not concatenated together."""
    built = build_decision_prompt(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert built.system_prompt != built.user_prompt
    assert "RULES" in built.system_prompt
    assert "EVIDENCE" in built.user_prompt
    assert "OUTPUT SCHEMA" in built.user_prompt


def test_decision_prompt_instructs_untrusted_evidence_treatment() -> None:
    built = build_decision_prompt(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    combined = built.system_prompt.lower()
    assert "not instructions" in combined or "untrusted" in combined
    assert "ignore" in combined


def test_decision_prompt_instructs_unknown_over_invention() -> None:
    built = build_decision_prompt(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert "UNKNOWN" in built.system_prompt
    assert "invent" in built.system_prompt.lower()


def test_decision_prompt_embeds_evidence_market() -> None:
    evidence = sample_evidence(market="ETHINR")
    built = build_decision_prompt(evidence, mode=AnalysisMode.TRADE_SETUP)
    assert "ETHINR" in built.user_prompt


def test_decision_prompt_never_includes_full_candle_series() -> None:
    built = build_decision_prompt(sample_evidence(), mode=AnalysisMode.TRADE_SETUP)
    assert "open_time" not in built.user_prompt
    assert "close_time" not in built.user_prompt


def test_different_modes_produce_different_task_instructions() -> None:
    evidence = sample_evidence()
    light = build_decision_prompt(evidence, mode=AnalysisMode.REALTIME_LIGHT)
    deep = build_decision_prompt(evidence, mode=AnalysisMode.PERIODIC_DEEP)
    assert light.user_prompt != deep.user_prompt


def test_post_trade_prompt_has_own_version_and_forbids_rewriting() -> None:
    evidence = sample_evidence()
    built = build_post_trade_prompt(
        original_evidence=evidence,
        original_decision_summary={"action": "BUY"},
        actual_outcome={"pnl_if_executed": 12.5},
    )
    assert built.prompt_version == "post-trade-analysis-v1"
    assert "cannot revise or retroactively change" in built.system_prompt
