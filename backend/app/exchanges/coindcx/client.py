"""Thin REST transport for CoinDCX. Owns the two base URLs CoinDCX splits
across (`public.coindcx.com` for market-data, `api.coindcx.com` for exchange
metadata + authenticated account endpoints), the shared rate limiters, and
the one reusable authenticated-request path. `provider.py` builds canonical
domain models on top of what this returns; nothing here leaks upward as
exchange-native shapes beyond this package.
"""

from __future__ import annotations

from typing import Any

from app.core.config import Settings
from app.core.security import mask_secret
from app.exchanges.coindcx import constants as c
from app.exchanges.coindcx.auth import build_authenticated_payload, sign_payload
from app.services.circuit_breaker import CircuitBreaker
from app.services.http_client import AsyncHTTPClient
from app.services.rate_limiter import RateLimiterRegistry


class CoinDCXRestClient:
    def __init__(
        self,
        settings: Settings,
        *,
        rate_limiters: RateLimiterRegistry | None = None,
        api_key: str | None = None,
        api_secret: str | None = None,
    ):
        self._settings = settings
        self._api_key = api_key
        self._api_secret = api_secret
        self._rate_limiters = rate_limiters or RateLimiterRegistry()

        public_limiter = self._rate_limiters.get_or_create(
            "coindcx:public",
            rate_per_sec=settings.coindcx_public_rate_limit_per_sec,
            max_concurrent=settings.coindcx_max_concurrent_requests,
        )
        private_limiter = self._rate_limiters.get_or_create(
            "coindcx:private",
            rate_per_sec=settings.coindcx_private_rate_limit_per_sec,
            max_concurrent=settings.coindcx_max_concurrent_requests,
        )

        self._market_client = AsyncHTTPClient(
            settings.coindcx_public_rest_base_url,
            exchange="coindcx",
            timeout_seconds=settings.coindcx_request_timeout_seconds,
            max_retries=settings.coindcx_max_retries,
            rate_limiter=public_limiter,
            circuit_breaker=CircuitBreaker(),
        )
        self._exchange_client = AsyncHTTPClient(
            settings.coindcx_rest_base_url,
            exchange="coindcx",
            timeout_seconds=settings.coindcx_request_timeout_seconds,
            max_retries=settings.coindcx_max_retries,
            rate_limiter=public_limiter,
            circuit_breaker=CircuitBreaker(),
        )
        self._private_client = AsyncHTTPClient(
            settings.coindcx_rest_base_url,
            exchange="coindcx",
            timeout_seconds=settings.coindcx_request_timeout_seconds,
            max_retries=settings.coindcx_max_retries,
            rate_limiter=private_limiter,
            circuit_breaker=CircuitBreaker(),
        )

    @property
    def has_credentials(self) -> bool:
        return bool(self._api_key and self._api_secret)

    async def aclose(self) -> None:
        await self._market_client.aclose()
        await self._exchange_client.aclose()
        await self._private_client.aclose()

    # --- public market data (public.coindcx.com) ---
    async def get_trade_history(self, pair: str, limit: int = 50) -> Any:
        # Documented bounds: default 30, max 500 (coindcx-official/rest-api).
        clamped_limit = max(1, min(limit, 500))
        return await self._market_client.request(
            "GET", c.PUBLIC_TRADE_HISTORY_PATH, params={"pair": pair, "limit": clamped_limit}
        )

    async def get_candles(
        self, pair: str, interval: str, start_ms: int | None = None, end_ms: int | None = None
    ) -> Any:
        params: dict[str, Any] = {"pair": pair, "interval": interval}
        if start_ms is not None:
            params["startTime"] = start_ms
        if end_ms is not None:
            params["endTime"] = end_ms
        return await self._market_client.request("GET", c.PUBLIC_CANDLES_PATH, params=params)

    async def get_orderbook(self, pair: str) -> Any:
        return await self._market_client.request(
            "GET", c.PUBLIC_ORDERBOOK_PATH, params={"pair": pair}
        )

    # --- exchange metadata (api.coindcx.com, no auth required) ---
    async def get_markets(self) -> Any:
        return await self._exchange_client.request("GET", c.MARKETS_PATH)

    async def get_markets_details(self) -> Any:
        return await self._exchange_client.request("GET", c.MARKETS_DETAILS_PATH)

    async def get_ticker(self) -> Any:
        return await self._exchange_client.request("GET", c.TICKER_PATH)

    # --- authenticated account endpoints (api.coindcx.com) ---
    def _require_credentials(self) -> None:
        if not self.has_credentials:
            from app.domain.errors import AuthenticationError

            raise AuthenticationError(
                "no CoinDCX API credentials configured for this account", exchange="coindcx"
            )

    async def _post_authenticated(self, path: str, extra: dict | None = None) -> Any:
        self._require_credentials()
        payload = build_authenticated_payload(extra)
        signed = sign_payload(self._api_key, self._api_secret, payload)  # type: ignore[arg-type]
        # Send the exact bytes that were signed — never re-serialize `payload`
        # through the HTTP client's own JSON encoder, which could reorder keys
        # or change whitespace and invalidate the signature.
        # Never log payload/signature contents — only a masked key id for correlation.
        return await self._private_client.request(
            "POST",
            path,
            content=signed.body_bytes,
            headers={**signed.headers, "X-Client-Key-Hint": mask_secret(self._api_key)},
        )

    async def get_user_balances(self) -> Any:
        return await self._post_authenticated(c.USER_BALANCES_PATH)

    async def get_user_info(self) -> Any:
        return await self._post_authenticated(c.USER_INFO_PATH)
