from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import create_deposit
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()


async def _titles(client: AsyncClient, h: dict[str, str]) -> list[tuple[str, str | None]]:
    r = await client.get("/api/v1/notifications", headers=h)
    assert r.status_code == 200, r.text
    return [(n["title"], n["link"]) for n in r.json()["items"] if n["category"] == "tenancy"]


async def test_a_notice_notifies_tenants_and_landlords_and_a_return_notifies_tenants(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w: dict[str, Any] = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}"
    r = await client.post(
        f"{url}/notice",
        headers=w["staff"],
        json={
            "given_by": "tenant",
            "given_on": TODAY.isoformat(),
            # Today: the tenancy ends now, so a return date can follow (D26).
            "last_day": TODAY.isoformat(),
            "note": "Private note",
        },
    )
    assert r.status_code == 201, r.text
    pages = {
        "tenant_h": "/tenancy?section=move-out",
        "landlord_h": f"/tenancies/{w['tenancy']}?section=move-out",
    }
    for who, page in pages.items():
        h = w[who]
        [(title, link)] = await _titles(client, h)
        assert title.startswith("A notice to end the tenancy at ") and title.endswith(
            "has been recorded"
        )
        assert link == page and "Private note" not in title
    assert await _titles(client, w["staff"]) == []  # the actor is never notified

    await create_deposit(migrator_engine, w["agency"], w["tenancy"], w["staff_user"])
    details = {
        "move_out_on": None,
        "keys_returned_on": None,
        "keys_note": "",
        "meters_read_on": None,
        "meter_readings": "",
        "deposit_response": "agreed",
        "deposit_returned_on": TODAY.isoformat(),
        "note": "",
    }
    assert (
        await client.put(f"{url}/move-out", headers=w["staff"], json=details)
    ).status_code == 200
    titles = [t for t, _ in await _titles(client, w["tenant_h"])]
    assert any(
        t.startswith("The deposit for ") and t.endswith("is recorded as returned") for t in titles
    )
    assert len(await _titles(client, w["landlord_h"])) == 1  # landlords are not told about returns

    # D26: clearing the date and recording it again tells nobody a second time.
    told = len(await _titles(client, w["tenant_h"]))
    for returned_on in (None, TODAY.isoformat()):
        r = await client.put(
            f"{url}/move-out",
            headers=w["staff"],
            json=details | {"deposit_returned_on": returned_on},
        )
        assert r.status_code == 200, r.text
    assert len(await _titles(client, w["tenant_h"])) == told


async def test_the_tenancy_category_has_an_email_switch(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    prefs = (await client.get("/api/v1/me/notification-preferences", headers=w["tenant_h"])).json()
    assert {"category": "tenancy", "email_enabled": True} in prefs["categories"]
