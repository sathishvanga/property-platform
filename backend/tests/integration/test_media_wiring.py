import pytest
from fastapi import Depends, FastAPI
from httpx import AsyncClient

from app.core.media import MediaStore, get_media
from tests.fakes import FakeMediaStore

pytestmark = pytest.mark.integration


async def test_app_uses_injected_media_store(
    app: FastAPI, client: AsyncClient, media: FakeMediaStore
) -> None:
    assert app.state.media is media


async def test_get_media_refuses_when_bucket_not_configured(app: FastAPI) -> None:
    from asgi_lifespan import LifespanManager
    from httpx import ASGITransport

    @app.get("/probe/media")
    async def probe(store: MediaStore = Depends(get_media)) -> dict[str, str]:
        return {"ok": "yes"}

    async with LifespanManager(app) as m:
        async with AsyncClient(transport=ASGITransport(app=m.app), base_url="http://t") as c:
            assert (await c.get("/probe/media")).status_code == 200
            app.state.settings = app.state.settings.model_copy(update={"media_bucket": ""})
            r = await c.get("/probe/media")
    assert r.status_code == 503 and r.json()["type"] == "service-unavailable"
