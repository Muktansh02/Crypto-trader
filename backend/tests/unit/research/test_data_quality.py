from __future__ import annotations

import datetime as dt
from decimal import Decimal

from app.domain.market import Candle, CandleInterval
from app.research.data_quality import build_data_quality_report, dataset_version_from_report


def make_candle(hour: int, price: float, *, symbol="BTC-USDT") -> Candle:
    start = dt.datetime(2025, 1, 1, tzinfo=dt.UTC)
    p = Decimal(str(price))
    return Candle(
        exchange="coindcx",
        symbol=symbol,
        interval=CandleInterval.ONE_HOUR,
        open_time=start + dt.timedelta(hours=hour),
        open=p,
        high=p + 1,
        low=p,
        close=p,
        volume=Decimal(100),
    )


class TestDataQualityReport:
    def test_full_coverage_no_gaps_is_acceptable(self):
        candles = [make_candle(h, 100 + h) for h in range(24)]
        report = build_data_quality_report(
            candles,
            exchange="coindcx",
            symbol="BTC-USDT",
            interval=CandleInterval.ONE_HOUR,
            requested_start=candles[0].open_time,
            requested_end=candles[-1].open_time + dt.timedelta(hours=1),
        )
        assert report.is_acceptable
        assert report.coverage_pct == Decimal(100)
        assert report.gaps == []
        assert report.duplicate_count == 0

    def test_missing_candles_produce_a_gap_and_low_coverage(self):
        candles = [make_candle(h, 100) for h in range(10)] + [
            make_candle(h, 100) for h in range(20, 30)
        ]
        report = build_data_quality_report(
            candles,
            exchange="coindcx",
            symbol="BTC-USDT",
            interval=CandleInterval.ONE_HOUR,
            requested_start=candles[0].open_time,
            requested_end=candles[-1].open_time + dt.timedelta(hours=1),
        )
        assert len(report.gaps) == 1
        assert report.gaps[0].missing_candles == 10
        assert report.coverage_pct < Decimal(100)
        assert not report.is_acceptable

    def test_duplicate_candles_are_counted(self):
        candles = [make_candle(0, 100), make_candle(0, 100), make_candle(1, 101)]
        report = build_data_quality_report(
            candles,
            exchange="coindcx",
            symbol="BTC-USDT",
            interval=CandleInterval.ONE_HOUR,
            requested_start=candles[0].open_time,
            requested_end=candles[-1].open_time + dt.timedelta(hours=1),
        )
        assert report.duplicate_count == 1

    def test_dataset_version_is_deterministic_for_identical_report(self):
        candles = [make_candle(h, 100) for h in range(5)]
        kwargs = dict(
            exchange="coindcx",
            symbol="BTC-USDT",
            interval=CandleInterval.ONE_HOUR,
            requested_start=candles[0].open_time,
            requested_end=candles[-1].open_time + dt.timedelta(hours=1),
        )
        report_a = build_data_quality_report(candles, **kwargs)
        report_b = build_data_quality_report(candles, **kwargs)
        assert (
            dataset_version_from_report(report_a).version
            == dataset_version_from_report(report_b).version
        )
