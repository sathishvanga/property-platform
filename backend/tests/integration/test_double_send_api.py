import asyncio
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.messages import service
from tests.factories import create_conversation
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _tenancy_body, _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def _count(engine: AsyncEngine, w: dict[str, Any], table: str) -> int:
    async with engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(w["agency"])}
        )
        n: int = (
            await conn.execute(
                text(f"SELECT count(*) FROM {table} WHERE agency_id = :a"),  # noqa: S608
                {"a": w["agency"]},
            )
        ).scalar_one()
    return n


async def test_a_repeated_conversation_is_the_first_one(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    body = _tenancy_body(w["tenancy"])

    async def start(who: str, json: Any) -> str:
        r = await client.post("/api/v1/conversations", headers=w[who], json=json)
        assert r.status_code == 201, r.text
        found: str = r.json()["id"]
        return found

    # Two at the same moment: one waits for the other, then finds it.
    a, b = await asyncio.gather(start("tenant_h", body), start("tenant_h", body))
    assert a == b == await start("tenant_h", body)
    for table in ("conversations", "messages", "notifications"):
        assert await _count(migrator_engine, w, table) == 1, table

    # Another subject, text or person is another conversation, and so is a later one.
    assert await start("tenant_h", _tenancy_body(w["tenancy"], subject="Keys")) != a
    assert await start("tenant_h", _tenancy_body(w["tenancy"], body="Hello again")) != a
    assert await start("staff", body) != a
    monkeypatch.setattr(service, "REPEAT_CONVERSATION_SECONDS", 0)
    assert await start("tenant_h", body) != a


async def test_a_repeated_message_is_the_first_one(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    conversation = await create_conversation(
        migrator_engine, w["agency"], w["property"], w["staff_user"], tenancy_id=w["tenancy"]
    )
    url = f"/api/v1/conversations/{conversation}/messages"

    async def send(who: str, body: str = "On my way") -> str:
        r = await client.post(url, headers=w[who], json={"body": body})
        assert r.status_code == 201, r.text
        found: str = r.json()["id"]
        return found

    a, b = await asyncio.gather(send("tenant_h"), send("tenant_h"))
    assert a == b
    assert await _count(migrator_engine, w, "messages") == 1
    assert await _count(migrator_engine, w, "notifications") == 1
    assert service.REPEAT_MESSAGE_SECONDS == 5 and service.REPEAT_CONVERSATION_SECONDS == 60
    assert len({a, await send("tenant_h", "Here now"), await send("staff")}) == 3
    monkeypatch.setattr(service, "REPEAT_MESSAGE_SECONDS", 0)
    assert await send("tenant_h") != a
    # A repeat is no way round the access rules.
    r = await client.post(url, headers=w["other_tenant_h"], json={"body": "On my way"})
    assert r.status_code == 404
