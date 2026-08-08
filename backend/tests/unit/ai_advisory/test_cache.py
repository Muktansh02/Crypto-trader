from __future__ import annotations

from app.ai_advisory.cache import DecisionCache, cache_key
from app.ai_advisory.decision import DecisionStatus, LLMDecisionContext
from tests.fixtures.sample_evidence import sample_evidence


def _decision_context(evidence, *, market: str = "BTCINR") -> LLMDecisionContext:
    return LLMDecisionContext(
        market=market,
        timestamp=evidence.timestamp,
        evidence_id=evidence.evidence_id,
        evidence_version=evidence.evidence_version,
        prompt_version="decision-analysis-v1",
        model="anthropic/claude-haiku-4.5",
        model_version="anthropic/claude-haiku-4.5",
        config_version="ai-advisory-config-v1",
        status=DecisionStatus.FALLBACK_NO_LLM,
        decision=None,
        failure_reason="test",
    )


def test_cache_key_identical_for_identical_inputs() -> None:
    evidence = sample_evidence()
    k1 = cache_key(
        evidence=evidence, model="m", prompt_version="v1", config_version="c1", bucket_seconds=60
    )
    k2 = cache_key(
        evidence=evidence, model="m", prompt_version="v1", config_version="c1", bucket_seconds=60
    )
    assert k1 == k2


def test_cache_key_differs_when_evidence_differs() -> None:
    k1 = cache_key(
        evidence=sample_evidence(current_price=100.0),
        model="m",
        prompt_version="v1",
        config_version="c1",
        bucket_seconds=60,
    )
    k2 = cache_key(
        evidence=sample_evidence(current_price=200.0),
        model="m",
        prompt_version="v1",
        config_version="c1",
        bucket_seconds=60,
    )
    assert k1 != k2


def test_cache_key_differs_when_model_differs() -> None:
    evidence = sample_evidence()
    k1 = cache_key(
        evidence=evidence, model="fast", prompt_version="v1", config_version="c1", bucket_seconds=60
    )
    k2 = cache_key(
        evidence=evidence, model="deep", prompt_version="v1", config_version="c1", bucket_seconds=60
    )
    assert k1 != k2


def test_cache_get_miss_then_put_then_hit() -> None:
    clock = [0.0]
    cache = DecisionCache(clock=lambda: clock[0])
    evidence = sample_evidence()
    decision = _decision_context(evidence)
    key = cache_key(
        evidence=evidence, model="m", prompt_version="v1", config_version="c1", bucket_seconds=60
    )

    assert cache.get(key) is None
    assert cache.misses == 1

    cache.put(key, decision, ttl_seconds=30.0)
    assert cache.get(key) is decision
    assert cache.hits == 1


def test_cache_entry_expires_after_ttl() -> None:
    clock = [0.0]
    cache = DecisionCache(clock=lambda: clock[0])
    evidence = sample_evidence()
    decision = _decision_context(evidence)
    key = cache_key(
        evidence=evidence, model="m", prompt_version="v1", config_version="c1", bucket_seconds=60
    )
    cache.put(key, decision, ttl_seconds=30.0)

    clock[0] = 29.0
    assert cache.get(key) is not None

    clock[0] = 31.0
    assert cache.get(key) is None


def test_cache_evicts_oldest_when_over_capacity() -> None:
    cache = DecisionCache(max_entries=2)
    evidence = sample_evidence()
    decision = _decision_context(evidence)

    cache.put("a", decision, ttl_seconds=1000)
    cache.put("b", decision, ttl_seconds=1000)
    cache.put("c", decision, ttl_seconds=1000)

    assert len(cache) == 2
    assert cache.get("a") is None  # oldest evicted
    assert cache.get("b") is not None
    assert cache.get("c") is not None
