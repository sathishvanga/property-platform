import uuid
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from botocore.exceptions import ClientError
from httpx import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import login_with_role
from tests.factories import create_membership, create_user, set_invite_sent
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration


async def test_admin_invites_lists_resends_and_removes(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    h = {"X-CSRF-Token": admin["csrf"]}

    r = await client.post(
        "/api/v1/members/invite",
        headers=h,
        json={"email": "New.Landlord@Example.com", "full_name": "New Landlord", "role": "landlord"},
    )
    assert r.status_code == 201, r.text
    invited = r.json()
    assert invited["status"] == "pending" and invited["role"] == "landlord"
    assert invited["email"] == "new.landlord@example.com"
    assert "new.landlord@example.com" in idp.users

    again = await client.post(
        "/api/v1/members/invite",
        headers=h,
        json={"email": "new.landlord@example.com", "full_name": "New Landlord", "role": "landlord"},
    )
    assert again.status_code == 201 and again.json()["membership_id"] == invited["membership_id"]
    # Spec 12, D22: the second invite and a resend inside 10 minutes send nothing more.
    assert idp.invites_resent == []

    listed = (await client.get("/api/v1/members")).json()
    assert {m["membership_id"] for m in listed["items"]} >= {invited["membership_id"]}

    resend = f"/api/v1/members/{invited['membership_id']}/resend-invite"
    assert (await client.post(resend, headers=h)).status_code == 409
    await set_invite_sent(
        migrator_engine,
        admin["agency"],
        UUID(invited["membership_id"]),
        datetime.now(UTC) - timedelta(minutes=11),
    )
    r = await client.post(resend, headers=h)
    assert (r.status_code, r.json()) == (200, {"email_sent": True})
    assert idp.invites_resent == ["new.landlord@example.com"]

    r = await client.delete(f"/api/v1/members/{invited['membership_id']}", headers=h)
    assert r.status_code == 204
    listed = (await client.get("/api/v1/members")).json()
    assert invited["membership_id"] not in {m["membership_id"] for m in listed["items"]}

    actions = [a["action"] for a in (await client.get("/api/v1/audit?limit=100")).json()["items"]]
    assert {"member.invite", "member.resend_invite", "member.remove"} <= set(actions)


async def test_resend_only_for_pending(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    active = await create_membership(
        migrator_engine, admin["agency"], await create_user(migrator_engine), "tenant"
    )
    r = await client.post(
        f"/api/v1/members/{active}/resend-invite", headers={"X-CSRF-Token": admin["csrf"]}
    )
    assert r.status_code == 409


async def test_cannot_remove_last_admin(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    r = await client.delete(
        f"/api/v1/members/{admin['membership']}", headers={"X-CSRF-Token": admin["csrf"]}
    )
    assert r.status_code == 409 and r.json()["type"] == "conflict"


async def test_staff_can_list_but_not_invite_the_team(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 12, D27: who is on the team stays an admin matter; staff hold `people.manage`,
    which covers landlords and tenants (test_invites.py has the allowed side)."""
    staff = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    assert (await client.get("/api/v1/members")).status_code == 200
    for role in ("agency_admin", "agency_staff"):
        r = await client.post(
            "/api/v1/members/invite",
            headers={"X-CSRF-Token": staff["csrf"]},
            json={"email": "x@example.com", "full_name": "X", "role": role},
        )
        assert r.status_code == 403, role
    assert idp.users == {}


async def test_tenant_cannot_list_members(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    await login_with_role(client, cognito, idp, migrator_engine, "tenant")
    assert (await client.get("/api/v1/members")).status_code == 403


async def test_members_pagination(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    for _ in range(2):
        await create_membership(
            migrator_engine, admin["agency"], await create_user(migrator_engine), "tenant"
        )
    first = (await client.get("/api/v1/members?limit=2")).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    second = (await client.get(f"/api/v1/members?limit=2&cursor={first['next_cursor']}")).json()
    assert len(second["items"]) == 1 and second["next_cursor"] is None


async def test_invalid_role_is_422(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    r = await client.post(
        "/api/v1/members/invite",
        headers={"X-CSRF-Token": admin["csrf"]},
        json={"email": "x@example.com", "full_name": "X", "role": "superuser"},
    )
    assert r.status_code == 422


async def test_membership_in_another_agency_is_404_even_if_own(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    from tests.factories import create_agency

    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    h = {"X-CSRF-Token": admin["csrf"]}
    other_agency = await create_agency(migrator_engine)
    own_elsewhere = await create_membership(
        migrator_engine, other_agency, admin["user"], "agency_admin"
    )
    someone_else = await create_membership(
        migrator_engine, other_agency, await create_user(migrator_engine), "tenant", "pending"
    )
    for mid in (own_elsewhere, someone_else):
        assert (await client.delete(f"/api/v1/members/{mid}", headers=h)).status_code == 404
        assert (
            await client.post(f"/api/v1/members/{mid}/resend-invite", headers=h)
        ).status_code == 404
    assert idp.invites_resent == []


async def test_bad_cursor_ids_are_400(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    from datetime import UTC, datetime

    from app.core.pagination import encode_cursor

    await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    bad = encode_cursor(datetime.now(UTC), "not-an-id")
    assert (await client.get(f"/api/v1/members?cursor={bad}")).status_code == 400
    assert (await client.get(f"/api/v1/audit?cursor={bad}")).status_code == 400


async def test_idp_failure_is_503_and_creates_nothing(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")

    async def boom(*_: object, **__: object) -> None:
        raise ClientError(
            {"Error": {"Code": "InternalErrorException", "Message": "secret@x"}}, "op"
        )

    idp.create_user = boom  # type: ignore[method-assign,assignment]
    r = await client.post(
        "/api/v1/members/invite",
        headers={"X-CSRF-Token": admin["csrf"]},
        json={"email": "x@example.com", "full_name": "X", "role": "tenant"},
    )
    assert (r.status_code, r.json()["detail"]) == (
        503,
        "We could not send the invite just now. Nothing was saved. "
        "Please try again in a few minutes.",
    )
    listed = (await client.get("/api/v1/members")).json()
    assert "x@example.com" not in {m["email"] for m in listed["items"]}


async def test_permanent_idp_error_on_resend_is_409(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """The provider no longer has the account: 409 and nothing is recorded as sent. An account
    that has set its own password cannot be sent a temporary one, so since spec 12 (D19) it
    gets the platform's invite email instead of a refusal."""
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    h = {"X-CSRF-Token": admin["csrf"]}
    email = f"resend-{uuid.uuid4().hex[:8]}@example.test"
    pending = await create_membership(
        migrator_engine,
        admin["agency"],
        await create_user(migrator_engine, email=email),
        "tenant",
        "pending",
    )
    long_ago = datetime.now(UTC) - timedelta(hours=1)
    await set_invite_sent(migrator_engine, admin["agency"], pending, long_ago)
    real_resend = idp.resend_invite

    async def boom(*_: object) -> None:
        raise ClientError(
            {"Error": {"Code": "UserNotFoundException", "Message": "secret@x aws text"}}, "op"
        )

    idp.resend_invite = boom  # type: ignore[method-assign,assignment]
    r = await client.post(f"/api/v1/members/{pending}/resend-invite", headers=h)
    assert r.status_code == 409 and r.json()["type"] == "conflict", r.text
    assert "secret" not in r.text and "aws text" not in r.text
    assert outbox.sent == []

    idp.resend_invite = real_resend  # type: ignore[method-assign]
    idp.resend_unsupported.add(email)
    r = await client.post(f"/api/v1/members/{pending}/resend-invite", headers=h)
    assert (r.status_code, r.json()) == (200, {"email_sent": True}), r.text
    assert [e.to for e in outbox.of_type("access.invite")] == [email]
    assert idp.invites_resent == []


async def test_can_remove_admin_when_another_exists(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    second = await create_membership(
        migrator_engine, admin["agency"], await create_user(migrator_engine), "agency_admin"
    )
    r = await client.delete(f"/api/v1/members/{second}", headers={"X-CSRF-Token": admin["csrf"]})
    assert r.status_code == 204


async def _invite(client: AsyncClient, csrf: str, email: str, name: str) -> Response:
    return await client.post(
        "/api/v1/members/invite",
        headers={"X-CSRF-Token": csrf},
        json={"email": email, "full_name": name, "role": "tenant"},
    )


async def test_invite_new_user_gets_inviter_typed_name(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    r = await _invite(client, admin["csrf"], "fresh@example.com", "Typed Name")
    assert r.status_code == 201
    assert r.json()["full_name"] == "Typed Name"


async def test_reinvite_after_cognito_user_deleted_relinks_instead_of_500(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    from sqlalchemy import text

    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    email = f"gone-{uuid.uuid4().hex[:8]}@example.com"
    old_id = await create_user(
        migrator_engine, email=email, sub=f"old-{uuid.uuid4()}", full_name="Gone Person"
    )
    r = await _invite(client, admin["csrf"], email.upper(), "Other Name")
    assert r.status_code == 201, r.text
    async with migrator_engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT id, cognito_sub, full_name FROM users WHERE email = :e"),
                {"e": email},
            )
        ).one()
    assert row[0] == old_id
    assert row[1] == idp.users[email] and not row[1].startswith("old-")
    assert row[2] == "Gone Person"


async def test_invite_existing_identity_with_matching_verified_email_succeeds(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    email = f"exists-{uuid.uuid4().hex[:8]}@example.com"
    idp.users[email] = f"sub-{uuid.uuid4()}"
    r = await _invite(client, admin["csrf"], email.upper(), "Typed")
    assert r.status_code == 201, r.text


@pytest.mark.parametrize(
    "stored,verified",
    [("other@example.com", True), ("{email}", False)],
    ids=["mismatch", "unverified"],
)
async def test_invite_existing_identity_refused_when_email_unverified_or_different(
    stored: str,
    verified: bool,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    from sqlalchemy import text

    admin = await login_with_role(client, cognito, idp, migrator_engine, "agency_admin")
    email = f"exists-{uuid.uuid4().hex[:8]}@example.com"
    idp.users[email] = f"sub-{uuid.uuid4()}"
    idp.existing_attrs[email] = (stored.format(email=email), verified)
    r = await _invite(client, admin["csrf"], email, "Typed")
    assert r.status_code == 409 and r.json()["type"] == "conflict"
    assert r.json()["detail"] == "This email can't be invited right now"
    async with migrator_engine.connect() as conn:
        n_users = (
            await conn.execute(text("SELECT count(*) FROM users WHERE email = :e"), {"e": email})
        ).scalar_one()
        denied = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM audit_log WHERE agency_id = :a "
                    "AND action = 'member.invite' AND outcome = 'denied' "
                    "AND metadata->>'reason' = 'existing_identity_email_mismatch'"
                ),
                {"a": admin["agency"]},
            )
        ).scalar_one()
    assert n_users == 0 and denied == 1
