"""Thin Redis wrapper for hot ticker/order-book caching (ARCHITECTURE.md §6:
"Redis for hot/last-value caching"). Redis is never a system of record —
everything it holds is reconstructable from Postgres, so a Redis outage
degrades read latency, not correctness.
"""

from __future__ import annotations

import json
from typing import Any

import redis.asyncio as redis_asyncio

from app.core.logging import get_logger

logger = get_logger(__name__)


class RedisCache:
    def __init__(self, redis_url: str):
        self._client = redis_asyncio.from_url(redis_url, decode_responses=True)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def set_json(
        self, key: str, value: dict[str, Any], ttl_seconds: int | None = None
    ) -> None:
        try:
            await self._client.set(key, json.dumps(value), ex=ttl_seconds)
        except Exception as exc:  # noqa: BLE001 - cache is best-effort, never fatal
            logger.warning("redis_cache_write_failed", key=key, error=str(exc))

    async def get_json(self, key: str) -> dict[str, Any] | None:
        try:
            raw = await self._client.get(key)
        except Exception as exc:  # noqa: BLE001
            logger.warning("redis_cache_read_failed", key=key, error=str(exc))
            return None
        return json.loads(raw) if raw else None


def ticker_cache_key(exchange: str, symbol: str) -> str:
    return f"ticker:{exchange}:{symbol}"


def orderbook_cache_key(exchange: str, symbol: str) -> str:
    return f"orderbook:{exchange}:{symbol}"
