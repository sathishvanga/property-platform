"""Spec 12, D33 and D34: an operator invites an admin to an agency, or creates the agency."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.platform.service import OPERATOR_TARGET_MESSAGE, SUSPENDED_WORKSPACE_MESSAGE
from tests.auth_helpers import login_as, login_as_operator, me
from tests.factories import (
    create_agency,
    create_membership,
    create_self_managed_workspace,
    create_user,
    make_operator,
    operator_audit_rows,
    set_last_login,
    set_workspace_state,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/operator"
REASON = "The only admin has left the company"


def _email() -> str:
    return f"admin-{uuid.uuid4().hex[:10]}@example.com"


async def test_a_recovery_admin_is_an_ordinary_invite(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    agency = await create_agency(migrator_engine)
    old_admin_email = _email()
    old_admin = await create_user(migrator_engine, email=old_admin_email)
    await create_membership(migrator_engine, agency, old_admin, "agency_admin")
    new_email = _email()
    body = {"email": new_email.upper(), "full_name": "  Rae Recovery ", "reason": REASON}
    url = f"{BASE}/workspaces/{agency}/admins"
    assert (await client.post(url, json=body)).status_code == 403  # no CSRF token
    for bad in (
        body | {"reason": "too short"},
        body | {"email": "not-an-email"},
        body | {"full_name": "   "},
    ):
        assert (await client.post(url, json=bad, headers=h)).status_code == 422, bad
    assert idp.users == {}
    r = await client.post(url, json=body, headers=h)
    assert r.status_code == 200, r.text
    people = {p["email"]: (p["full_name"], p["state"]) for p in r.json()["workspace"]["people"]}
    assert people == {
        old_admin_email: ("Test User", "active"),
        new_email: ("Rae Recovery", "invited"),
    }
    assert new_email in idp.users  # never signed in: the provider sends the temporary password
    assert [e.to for e in outbox.of_type("workspace.admin_invited")] == [old_admin_email]
    assert outbox.of_type("access.invite") == []
    assert (r.json()["emails_sent"], r.json()["emails_failed"]) == (1, 0)
    assert r.json()["invite_email_sent"] is True  # by the sign-in service
    history = r.json()["workspace"]["history"]
    assert (history[0]["action"], history[0]["reason"]) == ("workspace.admin_invite", REASON)
    [audited] = await operator_audit_rows(
        migrator_engine, operator["user"], "operator.admin_invite"
    )
    assert (audited["target_type"], audited["target_id"]) == ("agency", str(agency))
    assert list(audited["metadata"]) == ["action_id"]  # ids only: no email, no reason
    # The invited person signs in and is the admin: no second way of becoming one.
    signed_in = await login_as(client, cognito, sub=idp.users[new_email], email=new_email)
    assert signed_in.status_code == 302
    assert [(m["agency_id"], m["role"]) for m in (await me(client))["memberships"]] == [
        (str(agency), "agency_admin")
    ]


async def test_active_staff_become_admin_at_once_and_known_people_get_the_platform_email(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    agency = await create_agency(migrator_engine)
    staff_email, known_email = _email(), _email()
    staff = await create_user(migrator_engine, email=staff_email)
    await set_last_login(migrator_engine, staff)
    await create_membership(migrator_engine, agency, staff, "agency_staff")
    known = await create_user(migrator_engine, email=known_email)
    await set_last_login(migrator_engine, known)
    url = f"{BASE}/workspaces/{agency}/admins"
    promoted = await client.post(
        url, json={"email": staff_email, "full_name": "Sam Staff", "reason": REASON}, headers=h
    )
    assert promoted.status_code == 200, promoted.text
    workspace = promoted.json()["workspace"]
    assert {p["email"]: (p["role"], p["state"]) for p in workspace["people"]} == {
        staff_email: ("agency_admin", "active")
    }
    assert (workspace["admins"], workspace["staff"]) == (1, 0)  # one team role at a time
    assert [e.to for e in outbox.of_type("workspace.made_admin")] == [staff_email]
    assert outbox.of_type("workspace.admin_invited") == []  # there was nobody else to tell
    assert promoted.json()["invite_email_sent"] is None  # made an admin: nobody was invited
    invited = await client.post(
        url, json={"email": known_email, "full_name": "Kit Known", "reason": REASON}, headers=h
    )
    assert invited.status_code == 200
    assert [e.to for e in outbox.of_type("access.invite")] == [known_email]
    assert [e.to for e in outbox.of_type("workspace.admin_invited")] == [staff_email]
    assert (invited.json()["emails_sent"], invited.json()["emails_failed"]) == (2, 0)
    assert invited.json()["invite_email_sent"] is True
    assert idp.users == {}  # both had signed in before: no provider call
    already = await client.post(
        url, json={"email": staff_email, "full_name": "Sam Staff", "reason": REASON}, headers=h
    )
    assert (already.status_code, already.json()["detail"]) == (
        409,
        "This person is already an admin of this agency.",
    )
    owner = await create_user(migrator_engine)
    workspace_id, _ = await create_self_managed_workspace(migrator_engine, owner)
    wrong = await client.post(
        f"{BASE}/workspaces/{workspace_id}/admins",
        json={"email": _email(), "full_name": "No One", "reason": REASON},
        headers=h,
    )
    assert (wrong.status_code, wrong.json()["detail"]) == (
        409,
        "Only an agency can be given an admin.",
    )
    missing = await client.post(
        f"{BASE}/workspaces/{uuid.uuid4()}/admins",
        json={"email": _email(), "full_name": "No One", "reason": REASON},
        headers=h,
    )
    assert missing.status_code == 404
    assert idp.users == {}  # refused before any identity was created


async def test_nobody_is_invited_into_a_suspended_agency(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 12, D54: refused before any identity is made, with a plain reason. An invite that
    was already waiting when the agency was suspended still waits for it (D45)."""
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    agency = await create_agency(migrator_engine)
    email = _email()
    url = f"{BASE}/workspaces/{agency}/admins"
    body = {"email": email, "full_name": "Rae Recovery", "reason": REASON}
    await set_workspace_state(migrator_engine, agency, status="suspended")
    refused = await client.post(url, json=body, headers=h)
    assert (refused.status_code, refused.json()["detail"]) == (409, SUSPENDED_WORKSPACE_MESSAGE)
    assert idp.users == {} and outbox.sent == []
    assert (
        await operator_audit_rows(migrator_engine, operator["user"], "operator.admin_invite") == []
    )

    await set_workspace_state(migrator_engine, agency, status="active")
    r = await client.post(url, json=body, headers=h)
    assert r.status_code == 200, r.text
    await set_workspace_state(migrator_engine, agency, status="suspended")
    assert (await login_as(client, cognito, sub=idp.users[email], email=email)).status_code == 302
    waiting = await me(client)
    assert waiting["memberships"] == []
    assert [i["agency_status"] for i in waiting["pending_invites"]] == ["suspended"]
    await set_workspace_state(migrator_engine, agency, status="active")
    accepted = await client.post(
        "/api/v1/auth/me/invites/accept", headers={"X-CSRF-Token": waiting["csrf_token"]}
    )
    assert accepted.status_code == 204
    assert [m["role"] for m in (await me(client))["memberships"]] == ["agency_admin"]


async def test_an_operator_is_never_made_an_admin_from_the_console(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Security review M3 (spec 12, D52): an operator could name their own email, or a
    colleague's, and so read any agency's records. Refused for a new agency too."""
    sub, own_email = f"sub-{uuid.uuid4()}", _email()
    operator = await create_user(
        migrator_engine, sub=sub, email=own_email, full_name="Olive Operator"
    )
    await make_operator(migrator_engine, operator)
    signed_in = await login_as(client, cognito, sub=sub, email=own_email, name="Olive Operator")
    assert signed_in.status_code == 302, signed_in.text
    h = {"X-CSRF-Token": (await me(client))["csrf_token"]}
    colleague_email = _email()
    colleague = await create_user(migrator_engine, email=colleague_email)
    await set_last_login(migrator_engine, colleague)
    granted = await client.post(
        f"{BASE}/operators", json={"email": colleague_email, "reason": REASON}, headers=h
    )
    assert granted.status_code in (200, 201), granted.text
    outbox.sent.clear()
    agency = await create_agency(migrator_engine)
    for target in (own_email, colleague_email, colleague_email.upper()):
        r = await client.post(
            f"{BASE}/workspaces/{agency}/admins",
            json={"email": target, "full_name": "Olive Operator", "reason": REASON},
            headers=h,
        )
        assert (r.status_code, r.json()["detail"]) == (409, OPERATOR_TARGET_MESSAGE), target
    made = await client.post(
        f"{BASE}/workspaces",
        json={
            "name": f"Console Lettings {uuid.uuid4().hex[:6]}",
            "public_label": f"Console Lettings {uuid.uuid4().hex[:6]}",
            "admin_email": own_email,
            "admin_full_name": "Olive Operator",
            "reason": REASON,
        },
        headers=h,
    )
    assert (made.status_code, made.json()["detail"]) == (409, OPERATOR_TARGET_MESSAGE)
    assert idp.users == {} and outbox.sent == []
    assert [m for m in (await me(client))["memberships"] if m["role"] == "agency_admin"] == []
    assert await operator_audit_rows(migrator_engine, operator, "operator.admin_invite") == []
    assert await operator_audit_rows(migrator_engine, operator, "operator.workspace_create") == []


async def test_an_admin_invite_is_not_sent_twice_inside_ten_minutes(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Security review L5 (spec 12, D53): checked before the provider is called, for a person
    who has never signed in and for one who has."""
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    agency = await create_agency(migrator_engine)
    url = f"{BASE}/workspaces/{agency}/admins"
    new_email, known_email = _email(), _email()
    known = await create_user(migrator_engine, email=known_email)
    await set_last_login(migrator_engine, known)
    for email in (new_email, known_email):
        body = {"email": email, "full_name": "Rae Recovery", "reason": REASON}
        assert (await client.post(url, json=body, headers=h)).status_code == 200
        again = await client.post(url, json=body, headers=h)
        assert (again.status_code, again.json()["detail"]) == (
            409,
            "An invite was sent to this person in the last 10 minutes.",
        )
    assert idp.invites_resent == []  # no second temporary password
    assert [e.to for e in outbox.of_type("access.invite")] == [known_email]
    assert (
        len(await operator_audit_rows(migrator_engine, operator["user"], "operator.admin_invite"))
        == 2
    )


async def test_an_admin_invite_that_could_not_be_emailed_says_so(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 12, D63. This is the recovery path for an agency nobody can get into: the
    console must not say "Invite sent" when the one email that matters did not go, even
    though the email to the other admins did."""
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    agency = await create_agency(migrator_engine)
    old_admin = await create_user(migrator_engine, email=_email())
    await create_membership(migrator_engine, agency, old_admin, "agency_admin")
    known_email = _email()
    await set_last_login(migrator_engine, await create_user(migrator_engine, email=known_email))
    outbox.fail_next = 1  # the invite is the first email sent
    r = await client.post(
        f"{BASE}/workspaces/{agency}/admins",
        json={"email": known_email, "full_name": "Kit Known", "reason": REASON},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert (r.json()["emails_sent"], r.json()["emails_failed"]) == (1, 1)
    assert r.json()["invite_email_sent"] is False
    assert outbox.of_type("access.invite") == []
    # The invite itself stands: the person is listed as invited and can be sent it again.
    people = {p["email"]: p["state"] for p in r.json()["workspace"]["people"]}
    assert people[known_email] == "invited"
    # Other actions carry no such answer.
    suspended = await client.post(
        f"{BASE}/workspaces/{agency}/suspend", json={"reason": REASON}, headers=h
    )
    assert suspended.status_code == 200 and suspended.json()["invite_email_sent"] is None


async def test_an_operator_creates_an_agency_that_waits_like_any_other(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    email = _email()
    tag = uuid.uuid4().hex[:6]
    body = {
        "name": f"  Fourth Brand {tag} Lettings Ltd ",
        "public_label": f"Fourth Brand {tag}",
        "admin_email": email,
        "admin_full_name": "Gil Group",
        "reason": "A group that already has three agencies",
    }
    for bad in (
        body | {"name": "Property Platform Lettings"},
        body | {"public_label": "x"},
        body | {"admin_email": "nobody"},
        body | {"reason": "short"},
        body | {"admin_full_name": ""},
    ):
        assert (await client.post(f"{BASE}/workspaces", json=bad, headers=h)).status_code == 422
    assert idp.users == {}
    r = await client.post(f"{BASE}/workspaces", json=body, headers=h)
    assert r.status_code == 201, r.text
    workspace = r.json()["workspace"]
    assert (workspace["name"], workspace["public_label"]) == (
        f"Fourth Brand {tag} Lettings Ltd",
        f"Fourth Brand {tag}",
    )
    assert (workspace["kind"], workspace["status"], workspace["advertising_status"]) == (
        "agency",
        "active",
        "waiting",
    )
    assert workspace["admins"] == 0  # invited, not yet active
    assert [(p["email"], p["state"]) for p in workspace["people"]] == [(email, "invited")]
    assert [row["action"] for row in workspace["history"]] == [
        "workspace.admin_invite",
        "workspace.create",
    ]
    assert email in idp.users
    assert outbox.sent == []  # the provider sent the invite; there is no other admin to tell
    assert r.json()["invite_email_sent"] is True
    actions = [
        a["action"]
        for a in await operator_audit_rows(migrator_engine, operator["user"])
        if a["action"].startswith("operator.")
    ]
    assert actions == ["operator.workspace_create", "operator.admin_invite"]
    # The same agency is found on the list, at the head of the review queue's newest.
    listed = (await client.get(f"{BASE}/workspaces", params={"q": f"fourth brand {tag}"})).json()
    assert [w["id"] for w in listed["items"]] == [workspace["id"]]


async def test_an_admin_invite_for_a_person_who_was_only_added_elsewhere_makes_their_identity(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 12, D49: a workspace added this email without an invite, so the person has no
    sign-in identity and no name. The operator's invite is their first real one."""
    email = _email()
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO users (cognito_sub, email, full_name) "
                "VALUES ('unlinked:' || gen_random_uuid()::text, :e, '')"
            ),
            {"e": email},
        )
    operator = await login_as_operator(client, cognito, migrator_engine)
    agency = await create_agency(migrator_engine)
    r = await client.post(
        f"{BASE}/workspaces/{agency}/admins",
        json={"email": email, "full_name": "Rae Recovery", "reason": REASON},
        headers={"X-CSRF-Token": operator["csrf"]},
    )
    assert r.status_code == 200, r.text
    assert [(p["full_name"], p["email"], p["state"]) for p in r.json()["workspace"]["people"]] == [
        ("Rae Recovery", email, "invited")
    ]
    assert email in idp.users and outbox.of_type("access.invite") == []
    async with migrator_engine.connect() as conn:
        sub = (
            await conn.execute(text("SELECT cognito_sub FROM users WHERE email = :e"), {"e": email})
        ).scalar_one()
    assert sub == idp.users[email]
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    assert [m["role"] for m in (await me(client))["memberships"]] == ["agency_admin"]
