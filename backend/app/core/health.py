from fastapi import APIRouter

health_router = APIRouter(prefix="/api/health", tags=["health"])


@health_router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}
