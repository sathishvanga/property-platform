import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.main import create_app

pytestmark = pytest.mark.integration


async def test_ready_ok(client: AsyncClient) -> None:
    r = await client.get("/api/health/ready")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_ready_503_when_redis_unreachable(settings: Settings) -> None:
    broken = settings.model_copy(update={"redis_url": "redis://127.0.0.1:1/0"})
    app = create_app(broken)
    async with LifespanManager(app) as m:
        async with AsyncClient(transport=ASGITransport(app=m.app), base_url="http://t") as c:
            r = await c.get("/api/health/ready")
    assert r.status_code == 503
    assert r.json()["type"] == "service-unavailable"


async def test_app_user_statement_timeout(settings: Settings) -> None:
    engine = create_async_engine(settings.database_url)
    async with engine.connect() as conn:
        value = (await conn.execute(text("SHOW statement_timeout"))).scalar_one()
    await engine.dispose()
    assert value == "5s"
