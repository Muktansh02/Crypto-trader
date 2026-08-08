"""Deterministic, causal technical indicator library.

Design rules (see docs/strategy-engine.md "Look-Ahead Protection" and
"Warm-Up Handling"):

- Every indicator is a pure function of a `Sequence[Candle]` (or price series)
  up to and including index `i`. The value at index `i` NEVER depends on data
  at index > i. This is verified by `tests/unit/test_lookahead.py`, which
  re-runs each indicator on truncated slices and asserts prefix-stability.
- Indicators return one value per input candle. Before an indicator has enough
  history to be valid, the value is `None` (NOT_READY) — never silently 0.0.
- No external numerical library is used (no numpy/pandas dependency) so the
  Phase 6 engine has zero infra dependencies; this is a deliberate simplicity
  trade-off, not a performance claim — see "Known Limitations" in
  docs/strategy-engine.md.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.strategies.market_types import Candle

NOT_READY = None


def _closes(candles: Sequence[Candle]) -> list[float]:
    return [c.close for c in candles]


def sma(values: Sequence[float], period: int) -> list[float | None]:
    """Simple moving average. NOT_READY until `period` values are available."""
    if period < 1:
        raise ValueError("period must be >= 1")
    out: list[float | None] = [None] * len(values)
    window_sum = 0.0
    for i, v in enumerate(values):
        window_sum += v
        if i >= period:
            window_sum -= values[i - period]
        if i >= period - 1:
            out[i] = window_sum / period
    return out


def ema(values: Sequence[float], period: int) -> list[float | None]:
    """Exponential moving average, seeded by the SMA of the first `period` values."""
    if period < 1:
        raise ValueError("period must be >= 1")
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    k = 2.0 / (period + 1)
    seed = sum(values[:period]) / period
    out[period - 1] = seed
    prev = seed
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def rsi(values: Sequence[float], period: int = 14) -> list[float | None]:
    """Wilder's RSI. NOT_READY for the first `period` values."""
    n = len(values)
    out: list[float | None] = [None] * n
    if n <= period:
        return out
    gains = [0.0] * n
    losses = [0.0] * n
    for i in range(1, n):
        delta = values[i] - values[i - 1]
        gains[i] = max(delta, 0.0)
        losses[i] = max(-delta, 0.0)

    avg_gain = sum(gains[1 : period + 1]) / period
    avg_loss = sum(losses[1 : period + 1]) / period
    out[period] = _rsi_from_averages(avg_gain, avg_loss)

    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i] = _rsi_from_averages(avg_gain, avg_loss)
    return out


def _rsi_from_averages(avg_gain: float, avg_loss: float) -> float:
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def macd(
    values: Sequence[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    """Returns (macd_line, signal_line, histogram)."""
    ema_fast = ema(values, fast)
    ema_slow = ema(values, slow)
    macd_line: list[float | None] = [
        (f - s) if f is not None and s is not None else None
        for f, s in zip(ema_fast, ema_slow, strict=False)
    ]
    # signal = EMA of macd_line, but only over the contiguous non-None tail.
    first_valid = next((i for i, v in enumerate(macd_line) if v is not None), None)
    signal_line: list[float | None] = [None] * len(values)
    if first_valid is not None:
        tail = [v for v in macd_line[first_valid:] if v is not None]
        signal_tail = ema(tail, signal)
        for offset, val in enumerate(signal_tail):
            signal_line[first_valid + offset] = val
    histogram: list[float | None] = [
        (m - s) if m is not None and s is not None else None
        for m, s in zip(macd_line, signal_line, strict=False)
    ]
    return macd_line, signal_line, histogram


def atr(candles: Sequence[Candle], period: int = 14) -> list[float | None]:
    """Average True Range (Wilder smoothing)."""
    n = len(candles)
    out: list[float | None] = [None] * n
    if n == 0:
        return out
    true_ranges: list[float] = [0.0] * n
    true_ranges[0] = candles[0].high - candles[0].low
    for i in range(1, n):
        c, prev_close = candles[i], candles[i - 1].close
        true_ranges[i] = max(
            c.high - c.low,
            abs(c.high - prev_close),
            abs(c.low - prev_close),
        )
    if n <= period:
        return out
    avg = sum(true_ranges[1 : period + 1]) / period
    out[period] = avg
    for i in range(period + 1, n):
        avg = (avg * (period - 1) + true_ranges[i]) / period
        out[i] = avg
    return out


def bollinger_bands(
    values: Sequence[float], period: int = 20, num_std: float = 2.0
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    """Returns (upper, middle, lower) bands."""
    middle = sma(values, period)
    n = len(values)
    upper: list[float | None] = [None] * n
    lower: list[float | None] = [None] * n
    for i in range(n):
        mid = middle[i]
        if mid is None:
            continue
        window = values[i - period + 1 : i + 1]
        variance = sum((v - mid) ** 2 for v in window) / period
        std = variance**0.5
        upper[i] = mid + num_std * std
        lower[i] = mid - num_std * std
    return upper, middle, lower


def adx(candles: Sequence[Candle], period: int = 14) -> list[float | None]:
    """Average Directional Index (Wilder). Measures trend *strength*, not direction."""
    n = len(candles)
    out: list[float | None] = [None] * n
    if n < 2:
        return out

    plus_dm = [0.0] * n
    minus_dm = [0.0] * n
    tr = [0.0] * n
    for i in range(1, n):
        up_move = candles[i].high - candles[i - 1].high
        down_move = candles[i - 1].low - candles[i].low
        plus_dm[i] = up_move if (up_move > down_move and up_move > 0) else 0.0
        minus_dm[i] = down_move if (down_move > up_move and down_move > 0) else 0.0
        tr[i] = max(
            candles[i].high - candles[i].low,
            abs(candles[i].high - candles[i - 1].close),
            abs(candles[i].low - candles[i - 1].close),
        )

    if n <= 2 * period:
        return out

    smoothed_tr = sum(tr[1 : period + 1])
    smoothed_plus_dm = sum(plus_dm[1 : period + 1])
    smoothed_minus_dm = sum(minus_dm[1 : period + 1])
    dx_values: list[float | None] = [None] * n

    def _dx(plus: float, minus: float, tr_sum: float) -> float:
        if tr_sum == 0:
            return 0.0
        plus_di = 100 * (plus / tr_sum)
        minus_di = 100 * (minus / tr_sum)
        denom = plus_di + minus_di
        return 0.0 if denom == 0 else 100 * abs(plus_di - minus_di) / denom

    dx_values[period] = _dx(smoothed_plus_dm, smoothed_minus_dm, smoothed_tr)

    for i in range(period + 1, n):
        smoothed_tr = smoothed_tr - (smoothed_tr / period) + tr[i]
        smoothed_plus_dm = smoothed_plus_dm - (smoothed_plus_dm / period) + plus_dm[i]
        smoothed_minus_dm = smoothed_minus_dm - (smoothed_minus_dm / period) + minus_dm[i]
        dx_values[i] = _dx(smoothed_plus_dm, smoothed_minus_dm, smoothed_tr)

    first_dx = period
    last_needed = first_dx + period
    if last_needed >= n:
        return out
    adx_seed = sum(v for v in dx_values[first_dx : first_dx + period] if v is not None) / period
    out[last_needed] = adx_seed
    prev = adx_seed
    for i in range(last_needed + 1, n):
        dxv = dx_values[i]
        if dxv is None:
            continue
        prev = (prev * (period - 1) + dxv) / period
        out[i] = prev
    return out


def rate_of_change(values: Sequence[float], period: int = 10) -> list[float | None]:
    """ROC as a percentage: (v[i] - v[i-period]) / v[i-period] * 100."""
    n = len(values)
    out: list[float | None] = [None] * n
    for i in range(period, n):
        base = values[i - period]
        if base == 0:
            continue
        out[i] = (values[i] - base) / base * 100
    return out


def momentum(values: Sequence[float], period: int = 10) -> list[float | None]:
    """Simple momentum: v[i] - v[i-period]."""
    n = len(values)
    out: list[float | None] = [None] * n
    for i in range(period, n):
        out[i] = values[i] - values[i - period]
    return out


def vwap(candles: Sequence[Candle], period: int | None = None) -> list[float | None]:
    """Volume-weighted average price. If `period` is None, cumulative (session) VWAP;
    otherwise a rolling VWAP over the last `period` candles."""
    n = len(candles)
    out: list[float | None] = [None] * n
    if period is None:
        cum_pv = 0.0
        cum_v = 0.0
        for i, c in enumerate(candles):
            typical = (c.high + c.low + c.close) / 3
            cum_pv += typical * c.volume
            cum_v += c.volume
            out[i] = (cum_pv / cum_v) if cum_v > 0 else None
        return out
    for i in range(n):
        if i < period - 1:
            continue
        window = candles[i - period + 1 : i + 1]
        pv = sum(((c.high + c.low + c.close) / 3) * c.volume for c in window)
        v = sum(c.volume for c in window)
        out[i] = (pv / v) if v > 0 else None
    return out


def true_range_pct(candles: Sequence[Candle]) -> list[float | None]:
    """High/low range as a percentage of close — a cheap intracandle volatility proxy."""
    return [((c.high - c.low) / c.close * 100) if c.close else None for c in candles]


def volume_change_pct(candles: Sequence[Candle], period: int = 1) -> list[float | None]:
    volumes = [c.volume for c in candles]
    n = len(volumes)
    out: list[float | None] = [None] * n
    for i in range(period, n):
        base = volumes[i - period]
        out[i] = ((volumes[i] - base) / base * 100) if base else None
    return out
