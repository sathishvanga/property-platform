from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app


async def test_live_returns_ok() -> None:
    app = create_app(Settings())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.get("/api/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
