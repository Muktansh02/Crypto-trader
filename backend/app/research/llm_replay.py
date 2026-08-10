"""Historical LLM decision simulation/replay (task spec §"LLM Leakage" /
§"LLM Cost Control" / §"Experiment Replay").

Two hard rules enforced here:

1. **No leakage.** `build_evidence_for_bar` constructs a `DecisionEvidence`
   packet using only the strategy `Signal`/`FeatureSet`/`PositionState`
   already computed for the *current* simulated bar (all of which were
   themselves built from `MarketDataWindow`s that cannot contain a candle
   closing after `as_of` — see `app.strategies.market_types`). No future
   price, volume, indicator, forecast, regime, or news is ever visible to
   the evidence packet's `timestamp`.
2. **No per-candle API spend.** `DecisionCache` (already built for the live
   AI Advisory layer, `app.ai_advisory.cache`) is reused as-is, bucketed by
   `LLMSpec.decision_cache_bucket_seconds` — repeated bars within the same
   bucket never re-call the provider. `use_real_provider=False` (the
   `ExperimentConfig` default) forces the offline, deterministic
   `MockLLMProvider` regardless of `LLM_OPENROUTER_API_KEY`, so a research
   run never spends real money unless a caller explicitly opts in.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
from collections.abc import Coroutine
from datetime import datetime
from typing import Any, TypeVar

from app.ai_advisory.cache import DecisionCache
from app.ai_advisory.config import AnalysisMode, LLMAdvisoryConfig
from app.ai_advisory.decision import LLMDecisionContext
from app.ai_advisory.engine import EngineDependencies, LLMIntelligenceEngine
from app.ai_advisory.evidence import (
    DataQualityStatus,
    DecisionEvidence,
    EvidenceFreshness,
    PortfolioEvidence,
    RiskContextEvidence,
    StrategySignalEvidence,
)
from app.ai_advisory.providers.base import LLMProvider
from app.ai_advisory.providers.mock import MockLLMProvider
from app.domain.position import PositionState
from app.domain.signal import MarketRegime, Signal
from app.research.config import LLMSpec
from app.strategies.features.pipeline import FeatureSet

_T = TypeVar("_T")


def run_sync(coro: Coroutine[Any, Any, _T]) -> _T:
    """Runs an async coroutine from synchronous code (the `on_bar` hook is
    a plain sync callable — see `app.backtesting.replay.OnBarHook`).

    Mirrors `ForecastingService`'s own `asyncio.to_thread` pattern
    (`DECISIONS.md` ADR-029) at the *caller* boundary instead: the whole
    synchronous experiment run is expected to execute inside
    `await asyncio.to_thread(...)` from the API layer (`runner.py`), so
    there is normally no running loop here and `asyncio.run` is safe. The
    thread-pool fallback below only guards against a caller that forgot
    that contract (e.g. a test calling the pipeline directly from inside
    an async test)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def build_llm_provider(spec: LLMSpec, *, config: LLMAdvisoryConfig | None = None) -> LLMProvider:
    """Offline `MockLLMProvider` unless the experiment explicitly opts into
    a real provider AND an API key is actually configured — the same
    fail-safe default `app/api/v1/ai_router.py` uses."""
    if not spec.use_real_provider:
        return MockLLMProvider()
    cfg = config or LLMAdvisoryConfig()
    if cfg.openrouter_api_key.get_secret_value():
        from app.ai_advisory.providers.openrouter import OpenRouterProvider

        return OpenRouterProvider(config=cfg)
    return MockLLMProvider()


def build_engine(spec: LLMSpec, *, provider: LLMProvider | None = None) -> LLMIntelligenceEngine:
    """A historical replay over hundreds/thousands of bars would otherwise
    trip `LLMAdvisoryConfig`'s production-tuned rate/budget guards (10
    req/min, $2/day) after a handful of bars — even against the free,
    offline `MockLLMProvider`, since cost is estimated from the *routed
    model name*, not the actual provider used. When running the mock
    (default) path, the research harness uses deliberately generous
    guard limits so an ablation study can replay a full historical window
    without spurious `RATE_LIMITED`/`BUDGET_EXCEEDED` degradation; the real
    provider path (`use_real_provider=True`) keeps the env-configured
    production limits untouched, so opting into real spend is still
    protected by the normal budget guard."""
    if spec.use_real_provider:
        config = LLMAdvisoryConfig()
    else:
        config = LLMAdvisoryConfig(
            daily_budget_usd=1_000_000.0,
            monthly_budget_usd=1_000_000.0,
            max_cost_per_request_usd=1_000.0,
            max_requests_per_minute=1_000_000,
            max_requests_per_hour=1_000_000,
            max_concurrent_requests=8,
            cache_ttl_seconds=spec.decision_cache_bucket_seconds,
        )
    resolved_provider = provider or build_llm_provider(spec, config=config)
    return LLMIntelligenceEngine(
        EngineDependencies(provider=resolved_provider, config=config, cache=DecisionCache())
    )


def build_evidence_for_bar(
    *,
    signal: Signal,
    features: FeatureSet,
    position: PositionState,
    as_of: datetime,
    regime: MarketRegime,
    portfolio_value: float,
    available_capital: float,
    current_exposure_fraction: float,
    max_position_fraction: float,
) -> DecisionEvidence:
    """Builds the evidence packet for one simulated bar from data the
    strategy already had at `as_of` — never from anything computed later.
    `RiskContextEvidence`/`PortfolioEvidence` use the same conservative,
    always-populated-never-omitted convention the live evidence builder
    uses (`app/ai_advisory/evidence_builder.py`) since a real Risk Engine
    circuit-breaker state isn't threaded through here (variant D/E don't
    run the full `RiskEngine` — only variant F does, see `pipeline.py`)."""
    freshness = EvidenceFreshness(
        timestamp=as_of, source="research_backtest_replay", max_age_seconds=3600
    )
    close = features.close[-1]
    returns_pct = {}
    if len(features.close) >= 2 and features.close[-2]:
        returns_pct["1_bar"] = (close - features.close[-2]) / features.close[-2] * 100

    # `FeatureSet` has no `atr_pct` series (only raw `atr`) — derive the
    # percentage form `DecisionEvidence.volatility_atr_pct` expects rather
    # than looking up a field that doesn't exist.
    atr_value = features.latest("atr") if features.is_ready("atr") else None
    volatility_atr_pct = (
        (atr_value / close) * 100 if isinstance(atr_value, float) and close else None
    )

    return DecisionEvidence(
        timestamp=as_of,
        market=signal.market,
        timeframe=signal.timeframe,
        current_price=close,
        price_freshness=freshness,
        recent_returns_pct=returns_pct,
        volatility_atr_pct=volatility_atr_pct,
        volume=features.candles[-1].volume,
        trend_metrics={},
        momentum_metrics={},
        regime=regime,
        regime_freshness=freshness,
        strategy_signals=(
            StrategySignalEvidence(
                strategy_id=signal.strategy_id,
                strategy_version=signal.strategy_version,
                action=signal.action,
                strength=signal.strength.strength,
                confidence=signal.strength.model_confidence,
                reason=signal.reason,
                freshness=freshness,
            ),
        ),
        portfolio=PortfolioEvidence(
            current_exposure_fraction=max(0.0, min(1.0, current_exposure_fraction)),
            available_capital=max(0.0, available_capital),
            freshness=freshness,
        ),
        risk_context=RiskContextEvidence(
            max_position_fraction=max(0.0, min(1.0, max_position_fraction)),
            daily_loss_limit_breached=False,
            kill_switch_active=False,
            freshness=freshness,
        ),
        data_quality=DataQualityStatus.GOOD,
    )


def get_cached_or_analyze(
    engine: LLMIntelligenceEngine,
    evidence: DecisionEvidence,
    *,
    mode: AnalysisMode,
) -> LLMDecisionContext:
    """One call site: `LLMIntelligenceEngine.analyze` already checks its own
    injected `DecisionCache` before calling the provider (task requirement
    "cached decisions"/"decision sampling") — this function only adapts the
    async call to the sync `on_bar` boundary."""
    return run_sync(engine.analyze(evidence, mode=mode))
