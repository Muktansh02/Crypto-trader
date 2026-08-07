"""Feature engineering pipeline: RawMarketData -> Validation -> FeatureCalculation
-> FeatureSnapshot -> Strategy -> Signal.

The pipeline is deterministic: the same `MarketDataWindow` always produces the
same `FeatureSet`. See docs/strategy-engine.md "Feature Pipeline" for the
documented list of features and why each was chosen (no blind indicator
sprawl, per CLAUDE.md's task instructions).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from app.strategies.features import indicators as ind
from app.strategies.market_types import Candle, MarketDataWindow


class DataQualityIssue(str, Enum):
    EMPTY_WINDOW = "EMPTY_WINDOW"
    STALE_DATA = "STALE_DATA"
    NON_MONOTONIC_TIMESTAMPS = "NON_MONOTONIC_TIMESTAMPS"
    INVALID_OHLC = "INVALID_OHLC"
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"


@dataclass(frozen=True)
class DataQualityResult:
    ok: bool
    issue: DataQualityIssue | None = None
    detail: str = ""


def validate_market_data(
    window: MarketDataWindow,
    *,
    min_candles: int,
    max_staleness_seconds: float,
) -> DataQualityResult:
    """Data Quality Gate — see docs/strategy-engine.md.

    A strategy must not produce a tradeable signal unless data is present,
    fresh, valid, and internally consistent. `MarketDataWindow` construction
    already rejects invalid OHLC / non-monotonic timestamps / look-ahead by
    raising a `ValidationError`, so by the time we hold one, only freshness
    and sufficiency remain to check here.
    """
    if not window.candles:
        return DataQualityResult(False, DataQualityIssue.EMPTY_WINDOW, "no candles in window")
    if len(window.candles) < min_candles:
        return DataQualityResult(
            False,
            DataQualityIssue.INSUFFICIENT_HISTORY,
            f"have {len(window.candles)}, need {min_candles}",
        )
    if not window.is_fresh(max_staleness_seconds):
        age = (window.as_of - window.latest.close_time).total_seconds()  # type: ignore[union-attr]
        return DataQualityResult(
            False, DataQualityIssue.STALE_DATA, f"latest candle is {age:.0f}s old"
        )
    return DataQualityResult(True)


@dataclass(frozen=True)
class FeatureSet:
    """All computed feature series, aligned index-for-index with the input
    candles. Each field is `NOT_READY` (None) at index i until enough warm-up
    history exists — callers must check for None before using the latest
    value, never coerce to 0.
    """

    candles: tuple[Candle, ...]
    close: list[float]
    returns: list[float | None]
    log_returns: list[float | None]
    sma_fast: list[float | None]
    sma_slow: list[float | None]
    ema_fast: list[float | None]
    ema_slow: list[float | None]
    rsi: list[float | None]
    macd_line: list[float | None]
    macd_signal: list[float | None]
    macd_histogram: list[float | None]
    atr: list[float | None]
    bb_upper: list[float | None]
    bb_middle: list[float | None]
    bb_lower: list[float | None]
    adx: list[float | None]
    roc: list[float | None]
    momentum: list[float | None]
    vwap: list[float | None]
    volume_change_pct: list[float | None]
    high_low_range_pct: list[float | None]
    distance_from_sma_slow_pct: list[float | None]

    def latest(self, name: str) -> float | str | bool | None:
        series: list[Any] = getattr(self, name)
        return series[-1] if series else None

    def is_ready(self, *names: str) -> bool:
        """True iff every named series has a non-None value at the latest index."""
        return all(self.latest(name) is not None for name in names)

    def snapshot_values(self, names: tuple[str, ...]) -> dict[str, float | str | bool | None]:
        return {name: self.latest(name) for name in names}


@dataclass(frozen=True)
class FeatureConfig:
    sma_fast_period: int = 9
    sma_slow_period: int = 21
    ema_fast_period: int = 12
    ema_slow_period: int = 26
    rsi_period: int = 14
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    atr_period: int = 14
    bb_period: int = 20
    bb_std: float = 2.0
    adx_period: int = 14
    roc_period: int = 10
    momentum_period: int = 10
    vwap_period: int = 20


def compute_features(window: MarketDataWindow, config: FeatureConfig | None = None) -> FeatureSet:
    """Compute the full feature set for a validated `MarketDataWindow`.

    Deterministic and side-effect free: given the same window and config it
    always returns bit-identical output (see test_reproducibility.py).
    """
    cfg = config or FeatureConfig()
    candles = window.candles
    closes = [c.close for c in candles]

    returns: list[float | None] = [None]
    returns.extend(
        (closes[i] - closes[i - 1]) / closes[i - 1] if closes[i - 1] else None
        for i in range(1, len(closes))
    )
    log_returns: list[float | None] = [None]
    log_returns.extend(_safe_log_return(closes[i - 1], closes[i]) for i in range(1, len(closes)))

    macd_line, macd_signal, macd_hist = ind.macd(
        closes, cfg.macd_fast, cfg.macd_slow, cfg.macd_signal
    )
    bb_upper, bb_middle, bb_lower = ind.bollinger_bands(closes, cfg.bb_period, cfg.bb_std)
    sma_slow = ind.sma(closes, cfg.sma_slow_period)

    distance_from_sma_slow_pct: list[float | None] = [
        ((c - s) / s * 100) if s else None for c, s in zip(closes, sma_slow, strict=False)
    ]

    return FeatureSet(
        candles=tuple(candles),
        close=closes,
        returns=returns,
        log_returns=log_returns,
        sma_fast=ind.sma(closes, cfg.sma_fast_period),
        sma_slow=sma_slow,
        ema_fast=ind.ema(closes, cfg.ema_fast_period),
        ema_slow=ind.ema(closes, cfg.ema_slow_period),
        rsi=ind.rsi(closes, cfg.rsi_period),
        macd_line=macd_line,
        macd_signal=macd_signal,
        macd_histogram=macd_hist,
        atr=ind.atr(candles, cfg.atr_period),
        bb_upper=bb_upper,
        bb_middle=bb_middle,
        bb_lower=bb_lower,
        adx=ind.adx(candles, cfg.adx_period),
        roc=ind.rate_of_change(closes, cfg.roc_period),
        momentum=ind.momentum(closes, cfg.momentum_period),
        vwap=ind.vwap(candles, cfg.vwap_period),
        volume_change_pct=ind.volume_change_pct(candles),
        high_low_range_pct=ind.true_range_pct(candles),
        distance_from_sma_slow_pct=distance_from_sma_slow_pct,
    )


def _safe_log_return(prev: float, cur: float) -> float | None:
    import math

    if prev <= 0 or cur <= 0:
        return None
    return math.log(cur / prev)
