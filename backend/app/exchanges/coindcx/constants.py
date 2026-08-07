"""CoinDCX endpoint paths, channel names, and interval mapping — the single
place to edit when CoinDCX's API changes.

IMPORTANT — documentation access note (see DECISIONS.md ADR-009):
This session's network egress policy blocks `docs.coindcx.com` and
`coindcx.com` directly. The REST paths, field names, auth mechanism, and
`trade_history` field semantics below (including that `"s"` is the pair
symbol, not trade side) were verified against CoinDCX's official
documentation source, `github.com/coindcx-official/rest-api`
(`source/index.html.md`), which *is* reachable. That repository's `includes:`
manifest only lists `errors` and `hft` — it contains no WebSocket/Socket.IO
section at all, and no other reachable source (including third-party example
repos) yielded confirmed current channel/event names or payload shapes for
CoinDCX's real-time stream. The WebSocket constants below (`WS_EVENT_*`,
channel-naming helpers) are therefore last-known-good/best-effort, not
doc-verified, and isolated in this one module so they can be corrected in a
single place once WebSocket documentation is reachable — no change needed in
`client.py`, `provider.py`, or `websocket.py`. `websocket.py`'s parser is
written defensively for this reason: unrecognized event/channel shapes are
quarantined and counted, not treated as fatal, and every order-book push is
treated as a full snapshot rather than assuming unverified delta semantics.
"""

from __future__ import annotations

from app.domain.market import CandleInterval

# --- REST: public.coindcx.com ---
PUBLIC_TRADE_HISTORY_PATH = "/market_data/trade_history"
PUBLIC_CANDLES_PATH = "/market_data/candles"
PUBLIC_ORDERBOOK_PATH = "/market_data/orderbook"

# --- REST: api.coindcx.com ---
MARKETS_PATH = "/exchange/v1/markets"
MARKETS_DETAILS_PATH = "/exchange/v1/markets_details"
TICKER_PATH = "/exchange/ticker"
USER_BALANCES_PATH = "/exchange/v1/users/balances"
USER_INFO_PATH = "/exchange/v1/users/info"

# Only intervals CoinDCX's public candle endpoint is documented (last known)
# to accept. Do not add an interval here without confirming it against live
# docs — the platform must not silently request an unsupported interval.
SUPPORTED_CANDLE_INTERVALS: dict[CandleInterval, str] = {
    CandleInterval.ONE_MINUTE: "1m",
    CandleInterval.FIVE_MINUTES: "5m",
    CandleInterval.FIFTEEN_MINUTES: "15m",
    CandleInterval.THIRTY_MINUTES: "30m",
    CandleInterval.ONE_HOUR: "1h",
    CandleInterval.TWO_HOURS: "2h",
    CandleInterval.FOUR_HOURS: "4h",
    CandleInterval.SIX_HOURS: "6h",
    CandleInterval.EIGHT_HOURS: "8h",
    CandleInterval.TWELVE_HOURS: "12h",
    CandleInterval.ONE_DAY: "1d",
    CandleInterval.THREE_DAYS: "3d",
    CandleInterval.ONE_WEEK: "1w",
    CandleInterval.ONE_MONTH: "1M",
}


def interval_to_coindcx(interval: CandleInterval) -> str:
    try:
        return SUPPORTED_CANDLE_INTERVALS[interval]
    except KeyError as exc:
        raise ValueError(
            f"interval {interval} is not in CoinDCX's supported set: "
            f"{list(SUPPORTED_CANDLE_INTERVALS.values())}"
        ) from exc


# --- WebSocket (Socket.IO) — wss://stream.coindcx.com ---
WS_NAMESPACE = "/"
WS_EVENT_JOIN = "join"
WS_EVENT_LEAVE = "leave"

# Room/channel + payload-event naming (best-known; see module docstring).
WS_EVENT_NEW_TRADE = "new-trade"
WS_EVENT_DEPTH_SNAPSHOT = "depth-snapshot"
WS_EVENT_CANDLESTICK = "candlestick"
WS_EVENT_PRICE_CHANGE = "price-change"

KNOWN_WS_EVENTS = {
    WS_EVENT_NEW_TRADE,
    WS_EVENT_DEPTH_SNAPSHOT,
    WS_EVENT_CANDLESTICK,
    WS_EVENT_PRICE_CHANGE,
}


def trades_channel(exchange_symbol: str) -> str:
    return exchange_symbol


def candles_channel(exchange_symbol: str, interval: CandleInterval) -> str:
    return f"{exchange_symbol}_{interval_to_coindcx(interval)}"


def orderbook_channel(exchange_symbol: str) -> str:
    return f"{exchange_symbol}_book"
