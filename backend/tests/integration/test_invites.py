"""Spec 12, D18 to D24, D27 and D45: how an invite is delivered, how long it lasts, who may
send one, how it is accepted and what happens to one into a suspended workspace."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.access.invites import DAILY_CAP_MESSAGE, ON_TEAM_MESSAGE, SUSPENDED_INVITE_MESSAGE
from tests.auth_helpers import login_as, login_as_operator, login_with_role, me
from tests.factories import (
    audit_rows,
    create_agency,
    create_membership,
    create_user,
    set_invite_sent,
    set_last_login,
    set_workspace_state,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
APP = Path(__file__).resolve().parents[2] / "app"
ACCEPT = "/api/v1/auth/me/invites/accept"


def _email() -> str:
    return f"person-{uuid.uuid4().hex[:10]}@example.com"


def _invite(email: str, role: str = "landlord", **extra: Any) -> dict[str, Any]:
    return {"email": email, "full_name": "Pat Example", "role": role} | extra


async def _admin(
    client: AsyncClient, cognito: FakeCognito, idp: FakeIdentityProvider, engine: AsyncEngine
) -> tuple[dict[str, Any], dict[str, str]]:
    who = await login_with_role(client, cognito, idp, engine, "agency_admin")
    return who, {"X-CSRF-Token": who["csrf"]}


async def _row(engine: AsyncEngine, agency: UUID, membership: str | UUID) -> dict[str, Any]:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        row = (
            (
                await conn.execute(
                    text("SELECT status, invite_sent_at FROM memberships WHERE id = :m"),
                    {"m": str(membership)},
                )
            )
            .mappings()
            .one()
        )
        return dict(row)


async def test_a_person_who_has_signed_in_gets_the_platform_email_and_no_provider_call(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    known = await create_user(migrator_engine, email=email)
    await set_last_login(migrator_engine, known)
    calls_before = dict(idp.users)
    r = await client.post("/api/v1/members/invite", json=_invite(email, "agency_staff"), headers=h)
    assert r.status_code == 201, r.text
    assert (r.json()["state"], r.json()["user_id"]) == ("invited", str(known))
    assert r.json()["invite_expires_at"] is not None and r.json()["email_sent"] is True
    assert idp.users == calls_before and idp.invites_resent == []
    [sent] = outbox.of_type("access.invite")
    assert sent.to == email
    # The email names nobody and no workspace (spec D20).
    assert "Pat" not in sent.text and "Agency" not in sent.text and "/join" in sent.text
    assert sent.text.endswith("The invite can be used for 7 days.")
    invited = await audit_rows(migrator_engine, who["agency"], "member.invite")
    assert invited[0]["metadata"]["sent"] is True
    assert email not in str(invited)


async def test_the_invite_email_states_how_long_the_invite_really_lasts(
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Security review L9: the email said "7 days" whatever the setting was. Every way the
    platform's invite email is sent: a workspace's invite and the operator's two."""
    app.state.settings.invite_valid_days = 3
    who, h = await _admin(client, cognito, idp, migrator_engine)
    emails = [_email() for _ in range(3)]
    people = []
    for address in emails:
        people.append(await create_user(migrator_engine, email=address))
        await set_last_login(migrator_engine, people[-1])
    r = await client.post("/api/v1/members/invite", json=_invite(emails[0]), headers=h)
    assert r.status_code == 201, r.text
    assert (
        r.json()["invite_expires_at"][:10]
        == (datetime.now(UTC) + timedelta(days=3)).date().isoformat()
    )
    waiting = await create_membership(
        migrator_engine, who["agency"], people[1], "tenant", "pending"
    )
    await set_invite_sent(
        migrator_engine, who["agency"], waiting, datetime.now(UTC) - timedelta(days=1)
    )
    client.cookies.clear()
    operator = await login_as_operator(client, cognito, migrator_engine)
    oh = {"X-CSRF-Token": operator["csrf"]}
    resent = await client.post(f"/api/v1/operator/memberships/{waiting}/resend-invite", headers=oh)
    assert (resent.status_code, resent.json()) == (200, {"email_sent": True}), resent.text
    agency = await create_agency(migrator_engine)
    added = await client.post(
        f"/api/v1/operator/workspaces/{agency}/admins",
        json={"email": emails[2], "full_name": "Ada Admin", "reason": "The only admin has left"},
        headers=oh,
    )
    assert added.status_code == 200, added.text
    sent = outbox.of_type("access.invite")
    assert sorted(e.to for e in sent) == sorted(emails)
    assert {e.text.rsplit("join ", 1)[1] for e in sent} == {"The invite can be used for 3 days."}

    app.state.settings.invite_valid_days = 1
    outbox.sent.clear()
    client.cookies.clear()
    who, h = await _admin(client, cognito, idp, migrator_engine)
    one = await client.post("/api/v1/members/invite", json=_invite(emails[0]), headers=h)
    assert one.status_code == 201, one.text
    [single] = outbox.of_type("access.invite")
    assert single.text.endswith("The invite can be used for 1 day.")


async def test_a_new_person_gets_the_provider_email(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    r = await client.post("/api/v1/members/invite", json=_invite(email), headers=h)
    assert (r.status_code, r.json()["state"]) == (201, "invited")
    assert email in idp.users and idp.invites_suppressed == []
    assert outbox.of_type("access.invite") == []


async def test_an_identity_that_never_signed_in_here_is_sent_to_again(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Invited by another workspace and never signed in: the provider sends a new temporary
    password. Registered by themselves but never opened the app: the platform's email."""
    _, h = await _admin(client, cognito, idp, migrator_engine)
    waiting, registered = _email(), _email()
    idp.users[waiting] = f"sub-{uuid.uuid4()}"
    idp.users[registered] = f"sub-{uuid.uuid4()}"
    idp.resend_unsupported.add(registered)
    for email in (waiting, registered):
        r = await client.post("/api/v1/members/invite", json=_invite(email), headers=h)
        assert (r.status_code, r.json()["state"]) == (201, "invited")
    assert idp.invites_resent == [waiting]
    assert [e.to for e in outbox.of_type("access.invite")] == [registered]


async def test_a_landlord_can_be_added_without_an_invite(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    r = await client.post(
        "/api/v1/members/invite", json=_invite(email, send_invite=False), headers=h
    )
    assert (r.status_code, r.json()["state"]) == (201, "not_invited")
    assert r.json()["invited_at"] is None and r.json()["email_sent"] is False
    # Nothing is made at the provider until an invite is really sent (spec 12, D49).
    assert email not in idp.users and idp.invites_suppressed == [] and outbox.sent == []
    membership = r.json()["membership_id"]
    added = await audit_rows(migrator_engine, who["agency"], "member.invite")
    assert (added[-1]["metadata"]["sent"], added[-1]["metadata"]["added"]) == (False, True)
    # "Send invite" is the resend action; there is no wait after "not invited".
    sent = await client.post(f"/api/v1/members/{membership}/resend-invite", headers=h)
    assert (sent.status_code, sent.json()) == (200, {"email_sent": True})
    # The first real invite: the provider makes the identity and emails the password.
    assert email in idp.users and idp.invites_resent == [] and idp.invites_suppressed == []
    assert (await _row(migrator_engine, who["agency"], membership))["invite_sent_at"] is not None
    refused = await client.post(
        "/api/v1/members/invite",
        json=_invite(_email(), "agency_staff", send_invite=False),
        headers=h,
    )
    assert refused.status_code == 422
    assert "Only a landlord can be added without an invite" in refused.text


async def test_a_person_added_without_an_invite_gets_no_access_by_signing_in(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec D24: "Not invited" is a record, not access, also for a person with an account."""
    who, h = await _admin(client, cognito, idp, migrator_engine)
    sub, email = f"sub-{uuid.uuid4()}", _email()
    known = await create_user(migrator_engine, sub=sub, email=email)
    await set_last_login(migrator_engine, known)
    r = await client.post(
        "/api/v1/members/invite", json=_invite(email, send_invite=False), headers=h
    )
    assert (r.status_code, r.json()["state"]) == (201, "not_invited")
    assert outbox.sent == [] and email not in idp.users
    client.cookies.clear()
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    body = await me(client)
    assert body["memberships"] == [] and body["pending_invites"] == []
    row = await _row(migrator_engine, who["agency"], r.json()["membership_id"])
    assert (row["status"], row["invite_sent_at"]) == ("pending", None)


async def test_sign_in_activates_only_invites_that_have_not_expired(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    agency_live, agency_old, agency_never = [await create_agency(migrator_engine) for _ in range(3)]
    sub, email = f"sub-{uuid.uuid4()}", _email()
    user = await create_user(migrator_engine, sub=sub, email=email)
    live = await create_membership(migrator_engine, agency_live, user, "landlord", status="pending")
    old = await create_membership(migrator_engine, agency_old, user, "landlord", status="pending")
    never = await create_membership(
        migrator_engine, agency_never, user, "landlord", status="pending"
    )
    await set_invite_sent(migrator_engine, agency_old, old, datetime.now(UTC) - timedelta(days=8))
    await set_invite_sent(migrator_engine, agency_never, never, None)
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    body = await me(client)
    assert [m["id"] for m in body["memberships"]] == [str(live)]
    assert body["pending_invites"] == []  # expired and not-invited rows are not offered
    # Accept does exactly what sign-in does: the expired invite stays as it is.
    accepted = await client.post(ACCEPT, headers={"X-CSRF-Token": body["csrf_token"]})
    assert accepted.status_code == 204
    assert (await _row(migrator_engine, agency_old, old))["status"] == "pending"
    assert (await _row(migrator_engine, agency_never, never))["status"] == "pending"


async def test_sign_in_records_when_the_person_last_signed_in(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    sub, email = f"sub-{uuid.uuid4()}", _email()
    user = await create_user(migrator_engine, sub=sub, email=email)
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    async with migrator_engine.connect() as conn:
        at = (
            await conn.execute(text("SELECT last_login_at FROM users WHERE id = :u"), {"u": user})
        ).scalar_one()
    assert at is not None and at > datetime.now(UTC) - timedelta(minutes=1)


async def test_a_signed_in_person_accepts_without_signing_in_again(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "tenant")
    h = {"X-CSRF-Token": who["csrf"]}
    other = await create_agency(migrator_engine, "Second Lettings")
    pending = await create_membership(
        migrator_engine, other, who["user"], "landlord", status="pending"
    )
    [invite] = (await me(client))["pending_invites"]
    assert (invite["membership_id"], invite["agency_name"], invite["role"]) == (
        str(pending),
        "Second Lettings",
        "landlord",
    )
    assert invite["agency_status"] == "active"
    assert (await client.post(ACCEPT, headers=h)).status_code == 204
    after = await me(client)
    assert str(pending) in [m["id"] for m in after["memberships"]]
    assert after["pending_invites"] == []
    assert [n["id"] for n in after["new_memberships"]] == [str(pending)]
    # The person stays in the workspace they were working in.
    assert after["active_membership_id"] == str(who["membership"])
    activated = await audit_rows(migrator_engine, other, "membership.activate")
    assert [a["target_id"] for a in activated] == [str(pending)]
    # Pressing it again changes nothing.
    assert (await client.post(ACCEPT, headers=h)).status_code == 204
    assert (await client.post(ACCEPT)).status_code == 403  # no CSRF token


async def test_accepting_with_no_workspace_open_opens_the_new_one(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    """A person signed in with no access at all (the no-access screen, or `/join`) lands in the
    workspace they accepted, as their next sign-in would put them."""
    sub, email = f"sub-{uuid.uuid4()}", _email()
    user = await create_user(migrator_engine, sub=sub, email=email)
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    before = await me(client)
    assert before["memberships"] == [] and before["active_membership_id"] is None
    agency = await create_agency(migrator_engine, "Joined Lettings")
    pending = await create_membership(migrator_engine, agency, user, "agency_staff", "pending")
    r = await client.post(ACCEPT, headers={"X-CSRF-Token": before["csrf_token"]})
    assert r.status_code == 204
    after = await me(client)
    assert after["active_membership_id"] == str(pending)
    assert "properties.view" in after["permissions"]
    assert [n["id"] for n in after["new_memberships"]] == [str(pending)]


async def test_an_invite_into_a_suspended_workspace_waits_for_reinstatement(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    """Spec 12, D45: sign-in skips the invite silently and Accept says why; after the workspace
    is reinstated the same invite is accepted, while it is still inside its valid days."""
    suspended = await create_agency(migrator_engine, "Paused Lettings")
    sub, email = f"sub-{uuid.uuid4()}", _email()
    user = await create_user(migrator_engine, sub=sub, email=email)
    pending = await create_membership(migrator_engine, suspended, user, "landlord", "pending")
    await set_invite_sent(
        migrator_engine, suspended, pending, datetime.now(UTC) - timedelta(days=3)
    )
    await set_workspace_state(migrator_engine, suspended, status="suspended")

    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    body = await me(client)
    assert body["memberships"] == []
    assert [(i["membership_id"], i["agency_status"]) for i in body["pending_invites"]] == [
        (str(pending), "suspended")
    ]
    assert (await _row(migrator_engine, suspended, pending))["status"] == "pending"

    h = {"X-CSRF-Token": body["csrf_token"]}
    refused = await client.post(ACCEPT, headers=h)
    assert (refused.status_code, refused.json()["type"], refused.json()["detail"]) == (
        409,
        "workspace-suspended",
        SUSPENDED_INVITE_MESSAGE,
    )
    assert (await _row(migrator_engine, suspended, pending))["status"] == "pending"
    assert await audit_rows(migrator_engine, suspended, "membership.activate") == []

    await set_workspace_state(migrator_engine, suspended, status="active")
    assert (await client.post(ACCEPT, headers=h)).status_code == 204
    after = await me(client)
    assert [m["id"] for m in after["memberships"]] == [str(pending)]
    assert after["pending_invites"] == []


async def test_with_two_invites_waiting_sign_in_activates_neither(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    """Spec 12, D51 and D45: two invites wait, one of them into a suspended workspace. Sign-in
    activates nothing; Accept takes the one that is not held up, and the other one waits for
    its workspace."""
    suspended, working = [await create_agency(migrator_engine) for _ in range(2)]
    sub, email = f"sub-{uuid.uuid4()}", _email()
    user = await create_user(migrator_engine, sub=sub, email=email)
    held = await create_membership(migrator_engine, suspended, user, "tenant", "pending")
    free = await create_membership(migrator_engine, working, user, "tenant", "pending")
    await set_workspace_state(migrator_engine, suspended, status="suspended")
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    body = await me(client)
    assert body["memberships"] == []
    assert {i["membership_id"] for i in body["pending_invites"]} == {str(held), str(free)}
    h = {"X-CSRF-Token": body["csrf_token"]}
    assert (await client.post(ACCEPT, headers=h)).status_code == 204
    assert [m["id"] for m in (await me(client))["memberships"]] == [str(free)]
    # Nothing new can be accepted, and the one that is held up is the reason.
    again = await client.post(ACCEPT, headers=h)
    assert (again.status_code, again.json()["detail"]) == (409, SUSPENDED_INVITE_MESSAGE)

    # While suspended the invite can still run out, like any other.
    await set_invite_sent(migrator_engine, suspended, held, datetime.now(UTC) - timedelta(days=8))
    assert (await me(client))["pending_invites"] == []
    expired = await client.post(ACCEPT, headers=h)
    assert expired.status_code == 204
    await set_invite_sent(migrator_engine, suspended, held, datetime.now(UTC) - timedelta(days=2))

    # Reinstated: a later sign-in still activates nothing; the person accepts it.
    await set_workspace_state(migrator_engine, suspended, status="active")
    client.cookies.clear()
    assert (await login_as(client, cognito, sub=sub, email=email)).status_code == 302
    body = await me(client)
    assert [m["id"] for m in body["memberships"]] == [str(free)]
    assert [i["membership_id"] for i in body["pending_invites"]] == [str(held)]
    accepted = await client.post(
        ACCEPT, json={"membership_id": str(held)}, headers={"X-CSRF-Token": body["csrf_token"]}
    )
    assert accepted.status_code == 204
    assert {m["id"] for m in (await me(client))["memberships"]} == {str(held), str(free)}


async def test_resend_replaces_the_invite_and_waits_ten_minutes(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    membership = (
        await client.post("/api/v1/members/invite", json=_invite(email), headers=h)
    ).json()["membership_id"]
    url = f"/api/v1/members/{membership}/resend-invite"
    soon = await client.post(url, headers=h)
    assert (soon.status_code, soon.json()["detail"]) == (
        409,
        "An invite was sent to this person in the last 10 minutes.",
    )
    await set_invite_sent(
        migrator_engine, who["agency"], UUID(membership), datetime.now(UTC) - timedelta(days=9)
    )
    members = (await client.get("/api/v1/members")).json()["items"]
    assert next(m for m in members if m["membership_id"] == membership)["state"] == "invite_expired"
    resent = await client.post(url, headers=h)
    assert (resent.status_code, resent.json()) == (200, {"email_sent": True})
    assert idp.invites_resent == [email]
    row = await _row(migrator_engine, who["agency"], membership)
    assert row["status"] == "pending"
    assert row["invite_sent_at"] > datetime.now(UTC) - timedelta(minutes=1)
    resent = await audit_rows(migrator_engine, who["agency"], "member.resend_invite")
    assert [a["metadata"] for a in resent] == [{"sent": True}]


async def test_inviting_the_same_person_again_does_not_send_twice_inside_the_gap(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec D22: the invite form (and the property form) cannot be used to send one person
    email after email. Inside the gap the second invite changes nothing; after it, it is a
    resend."""
    who, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    known = await create_user(migrator_engine, email=email)
    await set_last_login(migrator_engine, known)
    first = await client.post("/api/v1/members/invite", json=_invite(email), headers=h)
    membership = first.json()["membership_id"]
    sent_at = (await _row(migrator_engine, who["agency"], membership))["invite_sent_at"]
    again = await client.post("/api/v1/members/invite", json=_invite(email), headers=h)
    assert (again.status_code, again.json()["state"]) == (201, "invited")
    assert again.json()["membership_id"] == membership
    # The answer is honest about it (spec 12, D63): the first invite went, this one did not.
    assert (first.json()["email_sent"], again.json()["email_sent"]) == (True, False)
    assert len(outbox.of_type("access.invite")) == 1
    assert (await _row(migrator_engine, who["agency"], membership))["invite_sent_at"] == sent_at
    audits = await audit_rows(migrator_engine, who["agency"], "member.invite")
    assert [a["metadata"]["sent"] for a in audits] == [True, False]

    await set_invite_sent(
        migrator_engine, who["agency"], UUID(membership), datetime.now(UTC) - timedelta(minutes=11)
    )
    later = await client.post("/api/v1/members/invite", json=_invite(email), headers=h)
    assert later.status_code == 201 and later.json()["email_sent"] is True
    assert len(outbox.of_type("access.invite")) == 2
    row = await _row(migrator_engine, who["agency"], membership)
    assert row["invite_sent_at"] > datetime.now(UTC) - timedelta(minutes=1)


async def test_an_invite_email_that_could_not_be_sent_is_reported_as_not_sent(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 12, D63: the invite, the resend and the restore say whether the email really
    went. The action itself still stands when the sender fails (D41)."""
    who, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    known = await create_user(migrator_engine, email=email)
    await set_last_login(migrator_engine, known)
    outbox.fail_next = 1
    r = await client.post("/api/v1/members/invite", json=_invite(email), headers=h)
    assert (r.status_code, r.json()["state"], r.json()["email_sent"]) == (201, "invited", False)
    membership = r.json()["membership_id"]
    long_ago = datetime.now(UTC) - timedelta(minutes=11)
    await set_invite_sent(migrator_engine, who["agency"], UUID(membership), long_ago)
    outbox.fail_next = 1
    resent = await client.post(f"/api/v1/members/{membership}/resend-invite", headers=h)
    assert (resent.status_code, resent.json()) == (200, {"email_sent": False})
    assert (await client.delete(f"/api/v1/members/{membership}", headers=h)).status_code == 204
    await set_invite_sent(migrator_engine, who["agency"], UUID(membership), long_ago)
    outbox.fail_next = 1
    restored = await client.post(f"/api/v1/members/{membership}/restore", headers=h)
    assert (restored.status_code, restored.json()["email_sent"]) == (200, False)
    assert outbox.sent == []
    # A person the platform has never seen is emailed by the sign-in service: sent.
    new = await client.post("/api/v1/members/invite", json=_invite(_email()), headers=h)
    assert (new.status_code, new.json()["email_sent"]) == (201, True)
    # The list of members carries no such field: it is about one call, not about the row.
    listed = (await client.get("/api/v1/members")).json()["items"]
    assert all("email_sent" not in m for m in listed)


async def test_inviting_someone_who_already_has_the_access_sends_nothing(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    known = await create_user(migrator_engine, email=email)
    await set_last_login(migrator_engine, known)
    held = await create_membership(migrator_engine, who["agency"], known, "landlord")
    r = await client.post("/api/v1/members/invite", json=_invite(email), headers=h)
    assert (r.status_code, r.json()["state"]) == (201, "active")
    assert r.json()["membership_id"] == str(held) and r.json()["email_sent"] is False
    assert outbox.sent == [] and idp.invites_resent == []


async def test_a_workspace_cannot_pass_its_daily_cap(
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _admin(client, cognito, idp, migrator_engine)
    app.state.settings.invite_daily_cap = 2
    first = await client.post("/api/v1/members/invite", json=_invite(_email()), headers=h)
    assert first.status_code == 201
    second = await client.post("/api/v1/members/invite", json=_invite(_email()), headers=h)
    assert second.status_code == 201
    over = await client.post("/api/v1/members/invite", json=_invite(_email()), headers=h)
    assert (over.status_code, over.json()["detail"]) == (409, DAILY_CAP_MESSAGE)
    assert len(idp.users) == 2  # the third never reached the provider
    # Adding a landlord without an invite counts too (spec 12, D49).
    quiet = await client.post(
        "/api/v1/members/invite", json=_invite(_email(), send_invite=False), headers=h
    )
    assert (quiet.status_code, quiet.json()["detail"]) == (409, DAILY_CAP_MESSAGE)
    # A resend is an invite email too.
    membership = first.json()["membership_id"]
    await set_invite_sent(
        migrator_engine, who["agency"], UUID(membership), datetime.now(UTC) - timedelta(hours=1)
    )
    resend = await client.post(f"/api/v1/members/{membership}/resend-invite", headers=h)
    assert (resend.status_code, resend.json()["detail"]) == (409, DAILY_CAP_MESSAGE)
    assert idp.invites_resent == []


async def test_a_person_holds_one_team_role(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _admin(client, cognito, idp, migrator_engine)
    email = _email()
    first = await client.post(
        "/api/v1/members/invite", json=_invite(email, "agency_staff"), headers=h
    )
    assert first.status_code == 201
    second = await client.post(
        "/api/v1/members/invite", json=_invite(email, "agency_admin"), headers=h
    )
    assert (second.status_code, second.json()["detail"]) == (409, ON_TEAM_MESSAGE)
    # The same person can still be a landlord as well.
    also = await client.post("/api/v1/members/invite", json=_invite(email, "landlord"), headers=h)
    assert also.status_code == 201


async def test_staff_invite_landlords_but_not_the_team(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    h = {"X-CSRF-Token": who["csrf"]}
    landlord = await client.post("/api/v1/members/invite", json=_invite(_email()), headers=h)
    assert landlord.status_code == 201
    team = await client.post(
        "/api/v1/members/invite", json=_invite(_email(), "agency_staff"), headers=h
    )
    assert team.status_code == 403
    again = await client.post(
        f"/api/v1/members/{landlord.json()['membership_id']}/resend-invite", headers=h
    )
    assert again.status_code == 409  # allowed for staff; refused only because it is too soon
    colleague = await create_membership(
        migrator_engine,
        who["agency"],
        await create_user(migrator_engine),
        "agency_staff",
        "pending",
    )
    team_row = await client.post(f"/api/v1/members/{colleague}/resend-invite", headers=h)
    assert team_row.status_code == 403


async def test_a_landlord_or_tenant_cannot_invite_anyone(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    for role in ("landlord", "tenant"):
        client.cookies.clear()
        who = await login_with_role(client, cognito, idp, migrator_engine, role)
        r = await client.post(
            "/api/v1/members/invite", json=_invite(_email()), headers={"X-CSRF-Token": who["csrf"]}
        )
        assert r.status_code == 403, role
    assert idp.users == {}


def test_every_place_that_can_invite_sends_the_queued_email() -> None:
    """`invite_member` (and `invite_and_report`, the same function with its outcome) queues
    the platform's email until the transaction commits. Each router whose service can reach
    it must send the queue after its commit."""
    callers = {
        path.relative_to(APP).as_posix()
        for path in APP.rglob("*.py")
        if path.name != "invites.py"
        and any(name in path.read_text() for name in ("invite_member(", "invite_and_report("))
    }
    assert callers == {
        "access/service.py",
        "access/router.py",
        "properties/service.py",
        "tenancies/service.py",
    }
    for router in ("access/router.py", "properties/router.py", "tenancies/router.py"):
        assert "send_queued_invite_emails(" in (APP / router).read_text(), router
