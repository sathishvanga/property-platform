"""POST /workspaces, GET and PATCH /workspaces/current, and switching into a new workspace."""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.workspaces import repository as workspaces_repo
from tests.auth_helpers import bearer_for_role, login_as, login_with_role, me
from tests.factories import audit_rows, create_agency, create_membership, create_user
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
BODY = {"name": "My properties", "public_label": "Private landlord"}


async def _user_only_session(
    client: AsyncClient, cognito: FakeCognito, engine: AsyncEngine, *, name: str = "Olivia Owner"
) -> dict[str, Any]:
    sub, email = f"sub-{uuid.uuid4()}", f"o-{uuid.uuid4().hex[:10]}@example.test"
    user = await create_user(engine, sub=sub, email=email, full_name=name)
    r = await login_as(client, cognito, sub=sub, email=email, name=name)
    assert r.status_code == 302, r.text
    body = await me(client)
    assert body["memberships"] == [] and body["active_membership_id"] is None
    return {"user": user, "sub": sub, "h": {"X-CSRF-Token": body["csrf_token"]}}


async def _agencies_owned_by(engine: AsyncEngine, user: uuid.UUID) -> list[tuple[Any, ...]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT id, name, kind, public_label FROM agencies WHERE owner_user_id = :u "
                "ORDER BY created_at"
            ),
            {"u": user},
        )
        return [tuple(r) for r in rows]


async def test_user_only_session_creates_a_workspace(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    caller = await _user_only_session(client, cognito, migrator_engine)
    r = await client.post(
        "/api/v1/workspaces",
        headers=caller["h"],
        json={"name": "  Flats by the river ", "public_label": " Private landlord "},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    workspace = body["workspace"]
    assert workspace["name"] == "Flats by the river"
    assert workspace["kind"] == "self_managed"
    assert workspace["public_label"] == "Private landlord"
    assert await _agencies_owned_by(migrator_engine, caller["user"]) == [
        (
            uuid.UUID(workspace["id"]),
            "Flats by the river",
            "self_managed",
            "Private landlord",
        )
    ]
    # The new membership is listed, but the session's active membership is unchanged.
    after = await me(client)
    assert after["active_membership_id"] is None
    assert [(m["id"], m["agency_kind"], m["role"]) for m in after["memberships"]] == [
        (body["membership_id"], "self_managed", "owner_landlord")
    ]
    rows = await audit_rows(migrator_engine, uuid.UUID(workspace["id"]), "workspace.create")
    assert [(a["outcome"], a["target_id"], a["actor_user_id"]) for a in rows] == [
        ("allowed", workspace["id"], caller["user"])
    ]
    # Ids only: no workspace name, label or person data in the audit metadata.
    assert rows[0]["metadata"] == {"membership_id": body["membership_id"]}


async def test_second_workspace_is_refused(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    caller = await _user_only_session(client, cognito, migrator_engine)
    first = await client.post("/api/v1/workspaces", headers=caller["h"], json=BODY)
    assert first.status_code == 201, first.text
    again = await client.post(
        "/api/v1/workspaces", headers=caller["h"], json={**BODY, "name": "Another"}
    )
    assert again.status_code == 409
    assert again.json()["type"] == "workspace-exists"
    assert len(await _agencies_owned_by(migrator_engine, caller["user"])) == 1


async def test_lost_race_is_refused_by_the_database(
    client: AsyncClient,
    cognito: FakeCognito,
    migrator_engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two concurrent creations both pass the pre-check; the unique index refuses the second."""
    caller = await _user_only_session(client, cognito, migrator_engine)

    async def never(*_: object) -> bool:
        return False

    monkeypatch.setattr(workspaces_repo, "owns_workspace", never)
    first = await client.post("/api/v1/workspaces", headers=caller["h"], json=BODY)
    assert first.status_code == 201, first.text
    second = await client.post("/api/v1/workspaces", headers=caller["h"], json=BODY)
    assert second.status_code == 409 and second.json()["type"] == "workspace-exists"
    assert len(await _agencies_owned_by(migrator_engine, caller["user"])) == 1


@pytest.mark.parametrize(
    "body",
    [
        {"public_label": "Private landlord"},
        {"name": "My properties"},
        {"name": "   ", "public_label": "Private landlord"},
        {"name": "My properties", "public_label": ""},
        {"name": "x" * 121, "public_label": "Private landlord"},
        {"name": "My properties", "public_label": "x" * 81},
        # The name rules of spec 12, D3 hold for a self-managed workspace too.
        {"name": "M", "public_label": "Private landlord"},
        {"name": "Property Platform Support", "public_label": "Private landlord"},
        {"name": "My properties", "public_label": "property platform"},
        {"name": "My properties", "public_label": "https://lets.example"},
        {"name": "<b>My properties</b>", "public_label": "Private landlord"},
    ],
)
async def test_create_validation(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine, body: dict[str, str]
) -> None:
    caller = await _user_only_session(client, cognito, migrator_engine)
    r = await client.post("/api/v1/workspaces", headers=caller["h"], json=body)
    assert r.status_code == 422, r.text
    assert await _agencies_owned_by(migrator_engine, caller["user"]) == []


async def test_cookie_creation_needs_csrf(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    caller = await _user_only_session(client, cognito, migrator_engine)
    r = await client.post("/api/v1/workspaces", json=BODY)
    assert r.status_code == 403 and r.json()["type"] == "csrf-failed"
    assert await _agencies_owned_by(migrator_engine, caller["user"]) == []


async def test_anonymous_cannot_create(client: AsyncClient) -> None:
    assert (await client.post("/api/v1/workspaces", json=BODY)).status_code == 401


async def test_switch_to_new_workspace_gives_full_session(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    caller = await _user_only_session(client, cognito, migrator_engine)
    created = (await client.post("/api/v1/workspaces", headers=caller["h"], json=BODY)).json()
    r = await client.post(
        "/api/v1/auth/switch-membership",
        headers=caller["h"],
        json={"membership_id": created["membership_id"]},
    )
    assert r.status_code == 204
    body = await me(client)
    assert "mfa_setup_required" not in body
    assert body["active_membership_id"] == created["membership_id"]
    assert "properties.manage" in body["permissions"]
    current = await client.get("/api/v1/workspaces/current")
    assert current.status_code == 200 and current.json() == created["workspace"]


async def test_bearer_creates_and_then_uses_the_workspace(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    sub = f"sub-{uuid.uuid4()}"
    await create_user(migrator_engine, sub=sub)
    auth = {"Authorization": f"Bearer {issuer.access_token(sub)}"}
    r = await client.post("/api/v1/workspaces", headers=auth, json=BODY)
    assert r.status_code == 201, r.text
    scoped = {**auth, "X-Membership-Id": r.json()["membership_id"]}
    current = await client.get("/api/v1/workspaces/current", headers=scoped)
    assert current.status_code == 200 and current.json() == r.json()["workspace"]


async def test_member_of_an_agency_can_also_create_a_workspace(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    landlord = await login_with_role(client, cognito, idp, migrator_engine, "landlord")
    h = {"X-CSRF-Token": landlord["csrf"]}
    r = await client.post("/api/v1/workspaces", headers=h, json=BODY)
    assert r.status_code == 201, r.text
    body = await me(client)
    assert body["active_membership_id"] == str(landlord["membership"])
    assert {m["agency_kind"] for m in body["memberships"]} == {"agency", "self_managed"}


async def test_get_current_for_agency_and_without_membership(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    r = await client.get("/api/v1/workspaces/current")
    assert r.status_code == 200
    assert r.json()["id"] == str(admin["agency"]) and r.json()["kind"] == "agency"
    assert r.json()["public_label"] == r.json()["name"]
    client.cookies.clear()
    await _user_only_session(client, cognito, migrator_engine)
    r = await client.get("/api/v1/workspaces/current")
    assert r.status_code == 403 and r.json()["type"] == "forbidden"


async def test_owner_updates_name_and_label(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    owner = await login_with_role(client, cognito, idp, migrator_engine, "owner_landlord")
    h = {"X-CSRF-Token": owner["csrf"]}
    r = await client.patch(
        "/api/v1/workspaces/current", headers=h, json={"public_label": " J. Smith Lettings "}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    details = body.pop("details")
    assert body == {
        "id": str(owner["agency"]),
        "name": "My properties",
        "kind": "self_managed",
        "public_label": "J. Smith Lettings",
        "status": "active",
        # A name of its own on listings waits for an operator's look (spec 12, D9 and D11).
        "advertising_status": "waiting",
    }
    # A self-managed workspace states nothing about itself.
    assert details["cmp_state"] == "not_recorded" and details["redress_scheme"] is None
    assert not any(details[f] for f in details if f not in ("cmp_state", "terms_accepted_at"))
    r = await client.patch("/api/v1/workspaces/current", headers=h, json={"name": "Flats"})
    assert r.json()["name"] == "Flats" and r.json()["public_label"] == "J. Smith Lettings"
    rows = await audit_rows(migrator_engine, owner["agency"], "workspace.update")
    assert [(a["outcome"], a["metadata"]) for a in rows] == [
        ("allowed", {"fields": ["public_label"]}),
        ("allowed", {"fields": ["name"]}),
    ]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"name": None},
        {"name": ""},
        {"public_label": "  "},
        {"public_label": "x" * 81},
        {"name": "Property Platform"},
        {"public_label": "https://lets.example"},
        {"public_label": "- Lets"},
    ],
)
async def test_update_validation(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    body: dict[str, Any],
) -> None:
    owner = await login_with_role(client, cognito, idp, migrator_engine, "owner_landlord")
    r = await client.patch(
        "/api/v1/workspaces/current", headers={"X-CSRF-Token": owner["csrf"]}, json=body
    )
    assert r.status_code == 422, r.text


async def test_an_agency_admin_updates_its_own_agency(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """Since migration 0024 the agency admin holds workspace.manage (spec 12, section 7)."""
    caller = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    other = await create_agency(migrator_engine, "Another Agency")
    r = await client.patch(
        "/api/v1/workspaces/current",
        headers={"X-CSRF-Token": caller["csrf"]},
        json={"name": "Renamed Agency"},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["id"], r.json()["name"]) == (str(caller["agency"]), "Renamed Agency")
    async with migrator_engine.connect() as conn:
        names = dict(
            (
                await conn.execute(
                    text("SELECT id, name FROM agencies WHERE id = ANY(:ids)"),
                    {"ids": [caller["agency"], other]},
                )
            ).all()
        )
    assert names == {caller["agency"]: "Renamed Agency", other: "Another Agency"}


@pytest.mark.parametrize("role", ["agency_staff", "landlord"])
async def test_update_needs_workspace_manage(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    role: str,
) -> None:
    caller = await login_with_role(client, cognito, idp, migrator_engine, role)
    r = await client.patch(
        "/api/v1/workspaces/current",
        headers={"X-CSRF-Token": caller["csrf"]},
        json={"name": "Renamed"},
    )
    assert r.status_code == 403 and r.json()["type"] == "forbidden"
    rows = await audit_rows(migrator_engine, caller["agency"], "permission.workspace.manage")
    assert [a["outcome"] for a in rows] == ["denied"]
    async with migrator_engine.connect() as conn:
        name = (
            await conn.execute(
                text("SELECT name FROM agencies WHERE id = :a"), {"a": caller["agency"]}
            )
        ).scalar_one()
    assert name != "Renamed"


async def test_co_owner_in_a_workspace_cannot_update_it(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    owner = await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord")
    co_owner = await create_user(migrator_engine, sub=f"sub-{uuid.uuid4()}")
    await create_membership(migrator_engine, owner["agency"], co_owner, "landlord")
    caller = await bearer_for_role(
        issuer, idp, migrator_engine, "landlord", owner["agency"], co_owner
    )
    r = await client.patch(
        "/api/v1/workspaces/current", headers=caller["headers"], json={"name": "Mine now"}
    )
    assert r.status_code == 403
    current = await client.get("/api/v1/workspaces/current", headers=caller["headers"])
    assert current.json()["name"] == "My properties"


class _Orig(Exception):
    def __init__(self, sqlstate: str, message: str) -> None:
        super().__init__(message)
        self.sqlstate = sqlstate


@pytest.mark.parametrize(
    ("sqlstate", "message", "expected"),
    [
        ("P0001", "workspace_exists", True),
        ("P0001", "something else", False),
        ("P0001", "workspace_exists and more", False),
        ("P0001", "<class 'asyncpg.exceptions.RaiseError'>: workspace_exists", True),
        ("P0001", "<class 'asyncpg.exceptions.RaiseError'>: other trigger", False),
        ("23505", "workspace_exists", False),
        ("23505", "duplicate key", False),
    ],
)
def test_only_workspace_exists_is_mapped_to_conflict(
    sqlstate: str, message: str, expected: bool
) -> None:
    from sqlalchemy.exc import DBAPIError

    from app.workspaces.service import _is_workspace_exists

    exc = DBAPIError("SELECT 1", None, _Orig(sqlstate, message))
    assert _is_workspace_exists(exc) is expected
