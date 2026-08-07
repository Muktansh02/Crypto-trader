"""Redis client factory."""

from functools import lru_cache

from redis.asyncio import Redis

from app.core.config import Settings, get_settings


@lru_cache
def get_redis_client(settings: Settings | None = None) -> Redis:
    settings = settings or get_settings()
    client: Redis = Redis.from_url(settings.redis_url, decode_responses=True)
    return client
