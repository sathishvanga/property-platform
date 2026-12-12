import time
from collections.abc import Awaitable, Callable

from fastapi import Request

from app.core.errors import RateLimited

WINDOW_SECONDS = 60


def rate_limit(bucket: str, setting: str) -> Callable[[Request], Awaitable[None]]:
    async def dependency(request: Request) -> None:
        limit: int = getattr(request.app.state.settings, setting)
        ip = request.client.host if request.client else "unknown"
        key = f"rl:{bucket}:{ip}:{int(time.time() // WINDOW_SECONDS)}"
        redis = request.app.state.redis
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, WINDOW_SECONDS)
        if count > limit:
            raise RateLimited(headers={"Retry-After": str(WINDOW_SECONDS)})

    return dependency
