"""In-memory decision cache.

Task requirement "DECISION CACHE": cache key considers market, a timestamp
bucket, the evidence fingerprint, model, prompt version, and relevant
config — so a materially-changed market situation (different evidence
fingerprint) never reuses a stale decision, but an identical re-evaluation
within the same bucket does not re-spend money.

In-memory only, matching every other piece of state in this repository
today (no DB exists yet — `ROADMAP.md` Phase 1). A size-bounded dict with
TTL eviction is sufficient for a single-process deployment; this is
documented as a known limitation in `docs/llm-architecture.md`.
"""

from __future__ import annotations

import hashlib
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

from app.ai_advisory.decision import LLMDecisionContext
from app.ai_advisory.evidence import DecisionEvidence


def cache_key(
    *,
    evidence: DecisionEvidence,
    model: str,
    prompt_version: str,
    config_version: str,
    bucket_seconds: float,
) -> str:
    bucket = int(evidence.timestamp.timestamp() // bucket_seconds) if bucket_seconds > 0 else 0
    payload = "|".join(
        [
            evidence.market,
            str(bucket),
            evidence.fingerprint(),
            model,
            prompt_version,
            config_version,
        ]
    )
    return hashlib.sha256(payload.encode()).hexdigest()


@dataclass
class _Entry:
    decision: LLMDecisionContext
    expires_at: float


class DecisionCache:
    """LRU-ish, TTL-bounded in-memory cache. `clock` is injectable for tests."""

    def __init__(self, *, max_entries: int = 512, clock: Callable[[], float] | None = None) -> None:
        self._max_entries = max_entries
        self._clock = clock or time.monotonic
        self._store: OrderedDict[str, _Entry] = OrderedDict()
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> LLMDecisionContext | None:
        entry = self._store.get(key)
        if entry is None:
            self.misses += 1
            return None
        if entry.expires_at < self._clock():
            del self._store[key]
            self.misses += 1
            return None
        self._store.move_to_end(key)
        self.hits += 1
        return entry.decision

    def put(self, key: str, decision: LLMDecisionContext, *, ttl_seconds: float) -> None:
        self._store[key] = _Entry(decision=decision, expires_at=self._clock() + ttl_seconds)
        self._store.move_to_end(key)
        while len(self._store) > self._max_entries:
            self._store.popitem(last=False)

    def clear(self) -> None:
        self._store.clear()

    def __len__(self) -> int:
        return len(self._store)
