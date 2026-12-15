"""owner_landlord in sessions: agency_kind everywhere, full session at once, never granted
directly."""

import uuid
from collections.abc import AsyncIterator

import pytest
from asgi_lifespan import LifespanManager
from fastapi import APIRouter, Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.access.service import ELEVATED_ROLES, grant_membership
from app.auth.deps import Ctx, get_ctx
from tests.auth_helpers import login_as, me
from tests.factories import (
    create_agency,
    create_membership,
    create_self_managed_workspace,
    create_user,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration

probe = APIRouter()


@probe.get("/probe/kind")
async def kind(ctx: Ctx = Depends(get_ctx)) -> dict[str, str]:
    return {"agency_kind": ctx.agency_kind, "role": ctx.role_key}


@pytest.fixture
async def c(app: FastAPI) -> AsyncIterator[AsyncClient]:
    app.include_router(probe)
    async with LifespanManager(app) as m:
        async with AsyncClient(
            transport=ASGITransport(app=m.app), base_url="http://test"
        ) as client:
            yield client


def _ids() -> tuple[str, str]:
    return f"sub-{uuid.uuid4()}", f"o-{uuid.uuid4().hex[:10]}@example.test"


def test_owner_landlord_is_granted_deliberately() -> None:
    assert "owner_landlord" in ELEVATED_ROLES


async def test_owner_login_gets_a_full_session_at_once(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = _ids()
    user = await create_user(migrator_engine, sub=sub, email=email)
    _, owner_m = await create_self_managed_workspace(migrator_engine, user)
    r = await login_as(client, cognito, sub=sub, email=email)
    assert r.headers["location"] == "http://test/"
    body = await me(client)
    assert "mfa_setup_required" not in body
    assert body["active_membership_id"] == str(owner_m)
    assert "workspace.manage" in body["permissions"]


async def test_me_lists_agency_kind_for_every_membership(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    sub, email = _ids()
    user = await create_user(migrator_engine, sub=sub, email=email)
    agency = await create_agency(migrator_engine, "Zeta Lettings")
    await create_membership(migrator_engine, agency, user, "landlord")
    workspace, owner_m = await create_self_managed_workspace(
        migrator_engine, user, name="Alpha flats"
    )
    await login_as(client, cognito, sub=sub, email=email)
    body = await me(client)
    kinds = {m["agency_name"]: m["agency_kind"] for m in body["memberships"]}
    assert kinds == {"Alpha flats": "self_managed", "Zeta Lettings": "agency"}
    # Memberships are ordered by agency name, so the workspace is the active one.
    assert body["active_membership_id"] == str(owner_m)
    assert "workspace.manage" in body["permissions"]
    assert "staff.invite" not in body["permissions"]
    assert body["new_memberships"] == []
    assert workspace


async def test_ctx_exposes_agency_kind(
    c: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    sub, _ = _ids()
    user = await create_user(migrator_engine, sub=sub)
    _, owner_m = await create_self_managed_workspace(migrator_engine, user)
    agency = await create_agency(migrator_engine)
    tenant_m = await create_membership(migrator_engine, agency, user, "tenant")
    auth = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    r = await c.get("/probe/kind", headers={**auth, "X-Membership-Id": str(owner_m)})
    assert r.json() == {"agency_kind": "self_managed", "role": "owner_landlord"}
    r = await c.get("/probe/kind", headers={**auth, "X-Membership-Id": str(tenant_m)})
    assert r.json() == {"agency_kind": "agency", "role": "tenant"}


async def test_bearer_owner_is_accepted(
    c: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    sub, _ = _ids()
    user = await create_user(migrator_engine, sub=sub)
    _, owner_m = await create_self_managed_workspace(migrator_engine, user)
    r = await c.get(
        "/probe/kind",
        headers={
            "Authorization": f"Bearer {issuer.access_token(sub)}",
            "X-Membership-Id": str(owner_m),
        },
    )
    assert r.status_code == 200
    assert r.json() == {"agency_kind": "self_managed", "role": "owner_landlord"}


async def test_grant_membership_refuses_owner_landlord(
    migrated_db: dict[str, str], migrator_engine: AsyncEngine
) -> None:
    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    other = await create_user(migrator_engine)
    engine = create_async_engine(migrated_db["app"])
    try:
        async with async_sessionmaker(engine)() as session:
            for user in (owner, other):
                with pytest.raises(ValueError, match="cannot be granted directly"):
                    await grant_membership(
                        session,
                        agency_id=workspace,
                        user_id=user,
                        role_key="owner_landlord",
                        invited_by=None,
                    )
    finally:
        await engine.dispose()


async def test_invite_cannot_name_owner_landlord(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    sub, email = _ids()
    agency = await create_agency(migrator_engine)
    admin = await create_user(migrator_engine, sub=sub, email=email)
    await create_membership(migrator_engine, agency, admin, "agency_admin")
    await login_as(client, cognito, sub=sub, email=email)
    csrf = (await me(client))["csrf_token"]
    r = await client.post(
        "/api/v1/members/invite",
        headers={"X-CSRF-Token": csrf},
        json={"email": "x@example.test", "full_name": "X", "role": "owner_landlord"},
    )
    assert r.status_code == 422
    assert idp.users == {}
