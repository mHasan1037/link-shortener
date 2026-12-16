import time

from fastapi import Request
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError

from app.core.config import settings
from app.services.redis_client import redis_client

_INCREMENT_WITH_TTL = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {count, redis.call('TTL', KEYS[1])}
"""


async def rate_limit_request(request: Request, call_next):
    if request.url.path in {"/health", "/metrics", "/docs", "/openapi.json", "/redoc"}:
        return await call_next(request)

    client_ip = request.client.host if request.client else "unknown"
    window = settings.RATE_LIMIT_WINDOW_SECONDS
    bucket = int(time.time()) // window
    key = f"rate-limit:{client_ip}:{bucket}"
    try:
        count, ttl = await redis_client.eval(_INCREMENT_WITH_TTL, 1, key, window)
    except RedisError:
        return await call_next(request)

    if int(count) > settings.RATE_LIMIT_REQUESTS:
        retry_after = max(1, int(ttl))
        return JSONResponse(
            status_code=429,
            content={"detail": "Rate limit exceeded"},
            headers={"Retry-After": str(retry_after)},
        )
    return await call_next(request)
