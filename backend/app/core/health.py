import logging

from fastapi import APIRouter, Request
from sqlalchemy import text

from app.core.errors import ServiceUnavailable

log = logging.getLogger(__name__)
health_router = APIRouter(prefix="/api/health", tags=["health"])


@health_router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@health_router.get("/ready")
async def ready(request: Request) -> dict[str, str]:
    try:
        async with request.app.state.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        await request.app.state.redis.ping()
    except Exception as exc:
        log.warning("readiness check failed", extra={"fields": {"error": type(exc).__name__}})
        raise ServiceUnavailable("dependency check failed") from exc
    return {"status": "ok"}
