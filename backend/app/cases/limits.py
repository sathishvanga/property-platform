"""Per-person hourly limits on new issues and complaints and on updates (spec D23), counted in
Redis after the commit like the message limit, so refusals use no quota. Inspections (spec 8b,
5.12) count new requests and inspections, and replies and comments, under their own kinds with
the same settings."""

import time
from typing import Literal
from uuid import UUID

from fastapi import Request

from app.core.errors import RateLimited

WINDOW_SECONDS = 3600
Kind = Literal["case", "case-update", "inspection", "inspection-update"]
_SETTINGS: dict[str, str] = {
    "case": "case_rate_per_hour",
    "case-update": "case_update_rate_per_hour",
    "inspection": "case_rate_per_hour",
    "inspection-update": "case_update_rate_per_hour",
}


def _key(kind: Kind, user_id: UUID) -> str:
    return f"rl:{kind}-user:{user_id}:{int(time.time() // WINDOW_SECONDS)}"


async def check(request: Request, kind: Kind, user_id: UUID) -> None:
    limit: int = getattr(request.app.state.settings, _SETTINGS[kind])
    used = await request.app.state.redis.get(_key(kind, user_id))
    if used is not None and int(used) >= limit:
        raise RateLimited(headers={"Retry-After": str(WINDOW_SECONDS)})


async def count(request: Request, kind: Kind, user_id: UUID) -> None:
    key = _key(kind, user_id)
    async with request.app.state.redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, WINDOW_SECONDS)
        await pipe.execute()
