from collections.abc import AsyncIterator

import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.main import create_app
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def frozen_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    # Pin the window so a minute rollover cannot reset counters mid-test.
    monkeypatch.setattr("app.core.ratelimit._now", lambda: 1_700_000_000.0)


@pytest.fixture
async def limited(settings: Settings, cognito: FakeCognito) -> AsyncIterator[AsyncClient]:
    s = settings.model_copy(
        update={"rate_limit_auth_per_minute": 3, "rate_limit_invite_per_minute": 2}
    )
    app = create_app(s, idp=FakeIdentityProvider(), http_transport=cognito.transport())
    async with LifespanManager(app) as m:
        # A distinct client address so other tests' counters do not interfere.
        transport = ASGITransport(app=m.app, client=("10.9.9.9", 1234))
        async with AsyncClient(transport=transport, base_url="http://test") as c:
            await app.state.redis.flushdb()
            yield c


async def test_login_is_rate_limited(limited: AsyncClient) -> None:
    codes = [(await limited.get("/api/v1/auth/login")).status_code for _ in range(4)]
    assert codes == [302, 302, 302, 429]
    r = await limited.get("/api/v1/auth/login")
    assert r.headers["retry-after"] == "60" and r.json()["type"] == "rate-limited"


async def test_mfa_endpoints_are_rate_limited(limited: AsyncClient) -> None:
    codes = [(await limited.post("/api/v1/auth/mfa/setup")).status_code for _ in range(4)]
    assert codes[:3] != [429] * 3 and codes[3] == 429
    assert (await limited.post("/api/v1/auth/mfa/verify")).status_code == 429


async def test_invite_is_rate_limited(limited: AsyncClient) -> None:
    codes = [(await limited.post("/api/v1/members/invite", json={})).status_code for _ in range(3)]
    assert 429 not in codes[:2] and codes[2] == 429
