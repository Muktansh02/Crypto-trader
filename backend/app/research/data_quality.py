"""Pre-backtest data quality report + dataset versioning (task spec
§"Data Quality Report"/"Data Versioning"/"Data Gap Handling").

Never silently fills a data gap — every gap is reported, and the caller
(`runner.py`) decides how to handle it per `ExperimentConfig` (skip the
period, reject the experiment outright, or proceed with a recorded
warning — interpolation is deliberately not offered as an automatic option
for OHLCV price data, since interpolating a price series can fabricate
price action that never happened; task spec explicitly permits
interpolation "only when appropriate," and no case in this codebase's
current scope qualifies)."""

from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass, field
from decimal import Decimal
from statistics import mean, pstdev

from app.domain.market import Candle, CandleInterval, interval_to_timedelta

# A price move (bar-over-bar close return) beyond this many standard
# deviations of the dataset's own return distribution is flagged as an
# outlier candidate for review — not automatically removed (task spec:
# "flag them", not "silently fix them").
OUTLIER_ZSCORE_THRESHOLD = 6.0


@dataclass
class TimestampGap:
    after: dt.datetime  # of the last candle before the gap
    before: dt.datetime  # of the first candle after the gap
    missing_candles: int


@dataclass
class DataQualityReport:
    exchange: str
    symbol: str
    interval: str
    requested_start: dt.datetime
    requested_end: dt.datetime
    candle_count: int
    expected_candle_count: int
    coverage_pct: Decimal
    duplicate_count: int
    gaps: list[TimestampGap] = field(default_factory=list)
    outlier_indices: list[int] = field(default_factory=list)
    invalid_value_count: int = 0
    is_acceptable: bool = True
    notes: list[str] = field(default_factory=list)

    @property
    def total_missing_candles(self) -> int:
        return sum(g.missing_candles for g in self.gaps)


def build_data_quality_report(
    candles: list[Candle],
    *,
    exchange: str,
    symbol: str,
    interval: CandleInterval,
    requested_start: dt.datetime,
    requested_end: dt.datetime,
    min_coverage_pct: Decimal = Decimal("90"),
) -> DataQualityReport:
    """Computes coverage, missing candles, duplicate candles, timestamp
    gaps, and outliers for one market/interval/period. Does not mutate
    `candles` and never fills gaps itself."""
    step = interval_to_timedelta(interval)

    seen_times: dict = {}
    duplicate_count = 0
    invalid_value_count = 0
    for c in candles:
        if c.open_time in seen_times:
            duplicate_count += 1
        seen_times[c.open_time] = seen_times.get(c.open_time, 0) + 1
        if (
            c.high < c.low
            or c.high < c.open
            or c.high < c.close
            or c.low > c.open
            or c.low > c.close
        ):
            invalid_value_count += 1  # already impossible per Candle's own validator, kept
            # as a defense-in-depth accounting check in case a future caller
            # bypasses Candle construction (e.g. an ORM row read directly).

    ordered = sorted(candles, key=lambda c: c.open_time)
    gaps: list[TimestampGap] = []
    for prev, cur in zip(ordered, ordered[1:], strict=False):
        expected_next = prev.open_time + step
        if cur.open_time > expected_next:
            # Number of whole steps between prev and cur, minus the one step
            # that is expected (prev -> its immediate next candle) — e.g.
            # prev=hour9, cur=hour20 with a 1h step is 11 steps apart, so 10
            # candles (hour10..hour19) are missing, not 11.
            missing = int((cur.open_time - prev.open_time) / step) - 1
            gaps.append(
                TimestampGap(after=prev.open_time, before=cur.open_time, missing_candles=missing)
            )

    total_span = requested_end - requested_start
    expected_candle_count = max(int(total_span / step), 1)
    unique_count = len(seen_times)
    coverage_pct = (
        (Decimal(unique_count) / Decimal(expected_candle_count)) * Decimal(100)
        if expected_candle_count
        else Decimal(0)
    )
    coverage_pct = min(coverage_pct, Decimal(100))

    outlier_indices: list[int] = []
    closes = [float(c.close) for c in ordered]
    if len(closes) >= 3:
        returns = [
            (closes[i] - closes[i - 1]) / closes[i - 1]
            for i in range(1, len(closes))
            if closes[i - 1]
        ]
        if len(returns) >= 2:
            mu = mean(returns)
            sigma = pstdev(returns) or 1e-12
            for i, r in enumerate(returns, start=1):
                if abs((r - mu) / sigma) > OUTLIER_ZSCORE_THRESHOLD:
                    outlier_indices.append(i)

    notes: list[str] = []
    is_acceptable = True
    if coverage_pct < min_coverage_pct:
        is_acceptable = False
        notes.append(
            f"coverage {coverage_pct:.2f}% below minimum required {min_coverage_pct}% "
            "— experiment should be flagged INSUFFICIENT_SAMPLE or rejected"
        )
    if duplicate_count:
        notes.append(f"{duplicate_count} duplicate candle(s) by open_time detected")
    if gaps:
        total_missing = sum(g.missing_candles for g in gaps)
        notes.append(f"{len(gaps)} timestamp gap(s), {total_missing} missing candle(s)")
    if outlier_indices:
        notes.append(
            f"{len(outlier_indices)} return outlier(s) beyond {OUTLIER_ZSCORE_THRESHOLD} sigma "
            "(review before trusting — not automatically removed)"
        )

    return DataQualityReport(
        exchange=exchange,
        symbol=symbol,
        interval=interval.value,
        requested_start=requested_start,
        requested_end=requested_end,
        candle_count=len(candles),
        expected_candle_count=expected_candle_count,
        coverage_pct=coverage_pct,
        duplicate_count=duplicate_count,
        gaps=gaps,
        outlier_indices=outlier_indices,
        invalid_value_count=invalid_value_count,
        is_acceptable=is_acceptable,
        notes=notes,
    )


@dataclass(frozen=True)
class DatasetVersionInfo:
    """Everything an experiment must identify about its input data (task
    spec §"Data Versioning"): version, source, coverage, missing-data
    handling, cleaning method, timezone."""

    version: str
    exchange: str
    symbol: str
    interval: str
    start: dt.datetime
    end: dt.datetime
    candle_count: int
    coverage_pct: Decimal
    gap_count: int
    duplicate_count: int
    source: str = "app.db.repository.get_candles (already-ingested TimescaleDB candles table)"
    cleaning_method: str = "none — raw stored candles, gaps reported not filled"
    timezone: str = "UTC"


def dataset_version_from_report(report: DataQualityReport) -> DatasetVersionInfo:
    fingerprint_payload = (
        f"{report.exchange}|{report.symbol}|{report.interval}|"
        f"{report.requested_start}|{report.requested_end}|{report.candle_count}"
    )
    version = "ds-" + hashlib.sha256(fingerprint_payload.encode()).hexdigest()[:12]
    return DatasetVersionInfo(
        version=version,
        exchange=report.exchange,
        symbol=report.symbol,
        interval=report.interval,
        start=report.requested_start,
        end=report.requested_end,
        candle_count=report.candle_count,
        coverage_pct=report.coverage_pct,
        gap_count=len(report.gaps),
        duplicate_count=report.duplicate_count,
    )
