"""CoinDCX response -> canonical domain model mapping.

This is the *only* place CoinDCX-native field names appear. Every function
here is defensive about missing/renamed fields (`.get(..., default)` with
sane fallbacks) because response shapes can drift without notice; malformed
or out-of-range values are turned into `DataValidationError` (via the
canonical model's own Pydantic validation) rather than silently accepted or
crashing the caller. See app/domain/market.py for the validation rules
themselves (positive prices, non-negative quantities, OHLC sanity, etc).
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from app.domain.errors import DataValidationError
from app.domain.market import (
    Candle,
    CandleInterval,
    Market,
    MarketStatus,
    OrderBook,
    OrderBookLevel,
    Ticker,
    Trade,
    TradeSide,
)

EXCHANGE_NAME = "coindcx"

_STATUS_MAP = {
    "active": MarketStatus.ACTIVE,
    "inactive": MarketStatus.INACTIVE,
    "delisted": MarketStatus.INACTIVE,
}


def _to_decimal(value: Any, *, field: str) -> Decimal:
    if value is None:
        raise DataValidationError(
            f"missing required field '{field}'", exchange=EXCHANGE_NAME, field=field
        )
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise DataValidationError(
            f"field '{field}' is not a valid number: {value!r}",
            exchange=EXCHANGE_NAME,
            field=field,
            value=value,
        ) from exc


def _to_decimal_optional(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _epoch_to_utc(value: Any, *, field: str) -> dt.datetime:
    if value is None:
        raise DataValidationError(
            f"missing required timestamp field '{field}'", exchange=EXCHANGE_NAME, field=field
        )
    try:
        ms = float(value)
    except (TypeError, ValueError) as exc:
        raise DataValidationError(
            f"field '{field}' is not a valid timestamp: {value!r}",
            exchange=EXCHANGE_NAME,
            field=field,
            value=value,
        ) from exc
    # CoinDCX timestamps are documented in epoch milliseconds; guard against a
    # value that's actually already in seconds (heuristic: < year ~2001 in ms).
    if ms < 10_000_000_000:
        ms *= 1000
    return dt.datetime.fromtimestamp(ms / 1000, tz=dt.UTC)


def canonical_symbol(base_currency: str, target_currency: str) -> str:
    return f"{base_currency.upper()}-{target_currency.upper()}"


def normalize_market(raw: dict) -> Market:
    try:
        base = raw.get("base_currency_short_name") or raw.get("base_currency") or ""
        target = raw.get("target_currency_short_name") or raw.get("target_currency") or ""
        exchange_symbol = raw.get("symbol") or raw.get("coindcx_name") or ""
        if not base or not target or not exchange_symbol:
            raise DataValidationError(
                "market record missing base/target currency or symbol",
                exchange=EXCHANGE_NAME,
                details={"raw_keys": list(raw.keys())},
            )
        return Market(
            exchange=EXCHANGE_NAME,
            symbol=canonical_symbol(base, target),
            exchange_symbol=exchange_symbol,
            base_currency=base.upper(),
            target_currency=target.upper(),
            min_quantity=_to_decimal_optional(raw.get("min_quantity")),
            max_quantity=_to_decimal_optional(raw.get("max_quantity")),
            min_notional=_to_decimal_optional(raw.get("min_notional")),
            price_precision=raw.get("target_currency_precision"),
            quantity_precision=raw.get("base_currency_precision"),
            step_size=_to_decimal_optional(raw.get("step")),
            order_types=list(raw.get("order_types") or []),
            status=_STATUS_MAP.get(str(raw.get("status", "")).lower(), MarketStatus.UNKNOWN),
            extra={
                k: raw[k]
                for k in ("ecode", "coindcx_name", "max_price", "min_price", "pair", "max_leverage")
                if k in raw
            },
        )
    except ValidationError as exc:
        raise DataValidationError(f"invalid market record: {exc}", exchange=EXCHANGE_NAME) from exc


def normalize_ticker(raw: dict, market: Market) -> Ticker:
    try:
        return Ticker(
            exchange=EXCHANGE_NAME,
            symbol=market.symbol,
            last_price=_to_decimal(raw.get("last_price"), field="last_price"),
            bid=_to_decimal_optional(raw.get("bid")),
            ask=_to_decimal_optional(raw.get("ask")),
            high_24h=_to_decimal_optional(raw.get("high")),
            low_24h=_to_decimal_optional(raw.get("low")),
            volume_24h=_to_decimal_optional(raw.get("volume")),
            change_24h_pct=_to_decimal_optional(raw.get("change_24_hour")),
            timestamp=(
                _epoch_to_utc(raw.get("timestamp"), field="timestamp")
                if raw.get("timestamp") is not None
                else dt.datetime.now(dt.UTC)
            ),
        )
    except (ValidationError, DataValidationError) as exc:
        if isinstance(exc, DataValidationError):
            raise
        raise DataValidationError(f"invalid ticker record: {exc}", exchange=EXCHANGE_NAME) from exc


def normalize_candle(raw: dict, *, symbol: str, interval: CandleInterval) -> Candle:
    try:
        open_time_raw = raw.get("time") if raw.get("time") is not None else raw.get("open_time")
        return Candle(
            exchange=EXCHANGE_NAME,
            symbol=symbol,
            interval=interval,
            open_time=_epoch_to_utc(open_time_raw, field="time"),
            open=_to_decimal(raw.get("open"), field="open"),
            high=_to_decimal(raw.get("high"), field="high"),
            low=_to_decimal(raw.get("low"), field="low"),
            close=_to_decimal(raw.get("close"), field="close"),
            volume=_to_decimal(raw.get("volume", 0), field="volume"),
        )
    except (ValidationError, DataValidationError) as exc:
        if isinstance(exc, DataValidationError):
            raise
        raise DataValidationError(f"invalid candle record: {exc}", exchange=EXCHANGE_NAME) from exc


def normalize_trade(raw: dict, *, symbol: str) -> Trade:
    try:
        # NOTE: CoinDCX's public trade_history response uses "s" for the market
        # *symbol/pair*, not trade side (confirmed against the official
        # coindcx-official/rest-api docs — see DECISIONS.md ADR-009). There is
        # no documented explicit side field; "m" (maker flag) is the closest
        # available signal and is mapped with the common maker/taker
        # convention (m=true -> resting order was a buy -> taker sold) as a
        # best-effort, non-authoritative annotation only — this value is
        # informational and is never used for trading decisions in this phase.
        side_raw = raw.get("side")
        maker_flag = raw.get("m")
        if isinstance(side_raw, str) and side_raw.lower() in ("buy", "sell"):
            side = TradeSide.BUY if side_raw.lower() == "buy" else TradeSide.SELL
        elif isinstance(maker_flag, bool):
            side = TradeSide.SELL if maker_flag else TradeSide.BUY
        else:
            side = TradeSide.UNKNOWN
        trade_id = str(
            raw.get("tradeId") or raw.get("id") or raw.get("T") or raw.get("timestamp") or ""
        )
        return Trade(
            exchange=EXCHANGE_NAME,
            symbol=symbol,
            trade_id=trade_id or "unknown",
            price=_to_decimal(
                raw.get("p") if raw.get("p") is not None else raw.get("price"), field="price"
            ),
            quantity=_to_decimal(
                raw.get("q") if raw.get("q") is not None else raw.get("quantity"), field="quantity"
            ),
            side=side,
            timestamp=_epoch_to_utc(
                raw.get("T") if raw.get("T") is not None else raw.get("timestamp"),
                field="timestamp",
            ),
        )
    except (ValidationError, DataValidationError) as exc:
        if isinstance(exc, DataValidationError):
            raise
        raise DataValidationError(f"invalid trade record: {exc}", exchange=EXCHANGE_NAME) from exc


def normalize_orderbook(
    raw: dict, *, symbol: str, is_snapshot: bool = True, sequence: int | None = None
) -> OrderBook:
    try:
        bids_raw = raw.get("bids", {}) or {}
        asks_raw = raw.get("asks", {}) or {}

        def _levels(book_side: dict, *, reverse: bool) -> list[OrderBookLevel]:
            levels = [
                OrderBookLevel(
                    price=_to_decimal(price, field="price"),
                    quantity=_to_decimal(qty, field="quantity"),
                )
                for price, qty in book_side.items()
            ]
            levels.sort(key=lambda lvl: lvl.price, reverse=reverse)
            return levels

        return OrderBook(
            exchange=EXCHANGE_NAME,
            symbol=symbol,
            bids=_levels(bids_raw, reverse=True),
            asks=_levels(asks_raw, reverse=False),
            timestamp=(
                _epoch_to_utc(raw.get("timestamp"), field="timestamp")
                if raw.get("timestamp") is not None
                else dt.datetime.now(dt.UTC)
            ),
            sequence=sequence,
            is_snapshot=is_snapshot,
        )
    except (ValidationError, DataValidationError) as exc:
        if isinstance(exc, DataValidationError):
            raise
        raise DataValidationError(
            f"invalid orderbook record: {exc}", exchange=EXCHANGE_NAME
        ) from exc
