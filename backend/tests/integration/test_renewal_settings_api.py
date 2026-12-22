import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.factories import audit_rows
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def test_settings_default_on_with_60_days_and_save(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    r = await client.get("/api/v1/renewal-settings", headers=w["staff"])
    assert r.status_code == 200 and r.json() == {
        "enabled": True,
        "lead_days": 60,
        "updated_at": None,
    }
    for days in (13, 181):
        r = await client.put(
            "/api/v1/renewal-settings",
            headers=w["staff"],
            json={"enabled": True, "lead_days": days},
        )
        assert (
            r.status_code == 422
            and r.json()["errors"][0]["msg"] == "Choose between 14 and 180 days"
        )
    r = await client.put(
        "/api/v1/renewal-settings", headers=w["staff"], json={"enabled": False, "lead_days": 90}
    )
    assert r.status_code == 200 and (r.json()["enabled"], r.json()["lead_days"]) == (False, 90)
    [row] = await audit_rows(migrator_engine, w["agency"], "renewal.settings")
    assert row["metadata"] == {"enabled": False, "lead_days": 90}
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await client.get("/api/v1/renewal-settings", headers=h)).status_code == 403
