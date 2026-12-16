from redis.exceptions import RedisError

from app.services.redis_client import redis_client
from app.core.observability import REDIS_CACHE_LOOKUPS


def _cache_key(short_code: str) -> str:
    return f"link:url:{short_code}"


async def get_cached_url(short_code: str) -> str | None:
    try:
        value = await redis_client.get(_cache_key(short_code))
        REDIS_CACHE_LOOKUPS.labels("hit" if value is not None else "miss").inc()
        return value
    except RedisError:
        REDIS_CACHE_LOOKUPS.labels("error").inc()
        return None


async def cache_url(short_code: str, url: str, ttl: int) -> None:
    try:
        await redis_client.set(_cache_key(short_code), url, ex=ttl)
    except RedisError:
        pass


async def invalidate_url(short_code: str) -> None:
    try:
        await redis_client.delete(_cache_key(short_code))
    except RedisError:
        pass
