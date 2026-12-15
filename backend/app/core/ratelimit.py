import time
from collections.abc import Awaitable, Callable

from fastapi import Request

from app.core.errors import RateLimited

WINDOW_SECONDS = 60


def _now() -> float:
    return time.time()


def client_ip(request: Request, hops: int) -> str:
    """Client address behind `hops` trusted proxies.

    Each trusted proxy appends the address it saw to X-Forwarded-For, so the
    real client is the hops-th entry from the right; entries further left are
    client-controlled and never used.
    """
    peer = request.client.host if request.client else "unknown"
    if hops <= 0:
        return peer
    hosts = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    return hosts[-hops] if len(hosts) >= hops else peer


def rate_limit(
    bucket: str,
    setting: str,
    *,
    window_seconds: int = WINDOW_SECONDS,
    detail: str | None = None,
) -> Callable[[Request], Awaitable[None]]:
    """At most `settings.<setting>` requests per client IP in each fixed window."""

    async def dependency(request: Request) -> None:
        settings = request.app.state.settings
        limit: int = getattr(settings, setting)
        ip = client_ip(request, settings.trusted_proxy_hops)
        key = f"rl:{bucket}:{ip}:{int(_now() // window_seconds)}"
        async with request.app.state.redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, window_seconds)
            count, _ = await pipe.execute()
        if count > limit:
            raise RateLimited(detail, headers={"Retry-After": str(window_seconds)})

    return dependency
