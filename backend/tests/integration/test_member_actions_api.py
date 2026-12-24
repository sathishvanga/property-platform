"""Spec 12, D22, D25 to D28: remove and cancel, restore, change role, leave, resend all
pending, and the access history on the person page."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.access.invites import DAILY_CAP_MESSAGE, ON_TEAM_MESSAGE
from app.access.members import (
    ERASED_MESSAGE,
    LAST_ADMIN_MESSAGE,
    NOT_REMOVED_MESSAGE,
    NOT_TEAM_MESSAGE,
    OTHER_WORKSPACE_MESSAGE,
    ROLE_NOT_ACTIVE_MESSAGE,
    SAME_ROLE_MESSAGE,
)
from app.access.router import NO_INVITE_IN_OWN_WORKSPACE
from app.access.service import ALREADY_ACCEPTED_MESSAGE
from tests.auth_helpers import bearer_for_role, login_with_role, me
from tests.factories import (
    audit_rows,
    create_agency,
    create_membership,
    create_user,
    set_invite_sent,
    set_last_login,
    set_user_erased,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
LONG_AGO = timedelta(days=9)
LEAVE = "/api/v1/members/leave"
TOO_SOON = "An invite was sent to this person in the last 10 minutes."


async def _as(
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
) -> tuple[dict[str, Any], dict[str, str]]:
    who = await login_with_role(client, cognito, idp, engine, role)
    return who, {"X-CSRF-Token": who["csrf"]}


async def _member(
    engine: AsyncEngine, agency: UUID, role: str, status: str = "active", *, signed_in: bool = True
) -> tuple[UUID, UUID, str]:
    email = f"{role}-{uuid.uuid4().hex[:10]}@example.test"
    user = await create_user(engine, email=email)
    if signed_in:
        await set_last_login(engine, user)
    return user, await create_membership(engine, agency, user, role, status=status), email


async def test_restore_is_a_new_invite(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_staff", client, cognito, idp, migrator_engine)
    _, membership, email = await _member(migrator_engine, who["agency"], "landlord")
    url = f"/api/v1/members/{membership}"
    not_removed = await client.post(f"{url}/restore", headers=h)
    assert (not_removed.status_code, not_removed.json()["detail"]) == (409, NOT_REMOVED_MESSAGE)
    assert (await client.delete(url, headers=h)).status_code == 204
    # The membership row was made a moment ago, so its invite counts as just sent.
    soon = await client.post(f"{url}/restore", headers=h)
    assert (soon.status_code, soon.json()["detail"]) == (409, TOO_SOON)
    await set_invite_sent(migrator_engine, who["agency"], membership, datetime.now(UTC) - LONG_AGO)
    restored = await client.post(f"{url}/restore", headers=h)
    assert restored.status_code == 200, restored.text
    assert (restored.json()["state"], restored.json()["status"]) == ("invited", "pending")
    assert restored.json()["email_sent"] is True
    assert restored.json()["invite_expires_at"] is not None
    assert [e.to for e in outbox.of_type("access.invite")] == [email]
    audits = await audit_rows(migrator_engine, who["agency"])
    assert [a["action"] for a in audits][-2:] == ["member.remove", "member.restore"]
    assert audits[-1]["metadata"] == {"sent": True}
    # Access is not given back silently: the person is listed as invited, not active.
    people = (await client.get("/api/v1/people", params={"group": "landlords"})).json()
    assert [(p["membership_id"], p["state"]) for p in people["items"]] == [
        (str(membership), "invited")
    ]


async def test_an_erased_person_cannot_be_restored(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    user, membership, _ = await _member(migrator_engine, who["agency"], "tenant", "removed")
    await set_user_erased(migrator_engine, user)
    r = await client.post(f"/api/v1/members/{membership}/restore", headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, ERASED_MESSAGE)


async def test_restore_counts_against_the_daily_cap_and_keeps_one_team_role(
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    agency: UUID = who["agency"]
    old = datetime.now(UTC) - LONG_AGO
    # Once staff, now an admin: the ended staff row cannot come back beside the admin row.
    user, was_staff, _ = await _member(migrator_engine, agency, "agency_staff", "removed")
    await create_membership(migrator_engine, agency, user, "agency_admin")
    await set_invite_sent(migrator_engine, agency, was_staff, old)
    r = await client.post(f"/api/v1/members/{was_staff}/restore", headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, ON_TEAM_MESSAGE)

    _, first, _ = await _member(migrator_engine, agency, "tenant", "removed")
    _, second, _ = await _member(migrator_engine, agency, "tenant", "removed")
    for membership in (first, second):
        await set_invite_sent(migrator_engine, agency, membership, old)
    app.state.settings.invite_daily_cap = 1
    assert (await client.post(f"/api/v1/members/{first}/restore", headers=h)).status_code == 200
    over = await client.post(f"/api/v1/members/{second}/restore", headers=h)
    assert (over.status_code, over.json()["detail"]) == (409, DAILY_CAP_MESSAGE)
    assert len(outbox.of_type("access.invite")) == 1


async def test_a_cancelled_invite_cannot_be_sent_again_at_once_through_the_invite_form(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """Invite, cancel, invite again: the same ten minute brake as on Restore, so the pair
    cannot be used to send one person email after email (spec 12, D22)."""
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    body = {
        "email": f"again-{uuid.uuid4().hex[:8]}@example.com",
        "full_name": "Pat Example",
        "role": "landlord",
    }
    first = await client.post("/api/v1/members/invite", json=body, headers=h)
    membership = first.json()["membership_id"]
    assert (await client.delete(f"/api/v1/members/{membership}", headers=h)).status_code == 204
    again = await client.post("/api/v1/members/invite", json=body, headers=h)
    assert (again.status_code, again.json()["detail"]) == (409, TOO_SOON)
    # Adding them back without an invite sends nothing, so it is allowed.
    quiet = await client.post(
        "/api/v1/members/invite", json=body | {"send_invite": False}, headers=h
    )
    assert (quiet.status_code, quiet.json()["state"]) == (201, "not_invited")
    assert quiet.json()["membership_id"] == membership
    assert idp.invites_resent == []


async def test_staff_manage_landlords_and_tenants_but_not_the_team(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_staff", client, cognito, idp, migrator_engine)
    _, tenant, _ = await _member(migrator_engine, who["agency"], "tenant")
    _, colleague, _ = await _member(migrator_engine, who["agency"], "agency_staff")
    _, gone, _ = await _member(migrator_engine, who["agency"], "agency_staff", "removed")
    _, applicant, _ = await _member(migrator_engine, who["agency"], "applicant")
    assert (await client.delete(f"/api/v1/members/{tenant}", headers=h)).status_code == 204
    assert (await client.delete(f"/api/v1/members/{colleague}", headers=h)).status_code == 403
    assert (await client.post(f"/api/v1/members/{gone}/restore", headers=h)).status_code == 403
    # An applicant's row has no actions in People (spec 9.4).
    assert (await client.delete(f"/api/v1/members/{applicant}", headers=h)).status_code == 403
    role = await client.post(
        f"/api/v1/members/{colleague}/role", json={"role": "agency_admin"}, headers=h
    )
    assert role.status_code == 403
    pending = await client.post("/api/v1/members/resend-pending", json={"group": "team"}, headers=h)
    assert pending.status_code == 403
    allowed = await client.post(
        "/api/v1/members/resend-pending", json={"group": "tenants"}, headers=h
    )
    assert allowed.status_code == 200


@pytest.mark.parametrize("role", ["landlord", "tenant"])
async def test_landlords_and_tenants_cannot_use_the_member_actions(
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as(role, client, cognito, idp, migrator_engine)
    _, other, _ = await _member(migrator_engine, who["agency"], "tenant")
    _, gone, _ = await _member(migrator_engine, who["agency"], "tenant", "removed")
    assert (await client.delete(f"/api/v1/members/{other}", headers=h)).status_code == 403
    assert (await client.post(f"/api/v1/members/{gone}/restore", headers=h)).status_code == 403
    for group in ("team", "landlords", "tenants"):
        r = await client.post("/api/v1/members/resend-pending", json={"group": group}, headers=h)
        assert r.status_code == 403, group
    role_change = await client.post(
        f"/api/v1/members/{other}/role", json={"role": "agency_staff"}, headers=h
    )
    assert role_change.status_code == 403


async def test_the_owner_of_a_self_managed_workspace_manages_but_does_not_invite(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 12, 6.2: the owner can resend, remove and restore; a joint landlord is added from a
    property and a tenant with a tenancy, never from People."""
    who, h = await _as("owner_landlord", client, cognito, idp, migrator_engine)
    agency: UUID = who["agency"]
    _, joint, email = await _member(migrator_engine, agency, "landlord", "pending")
    await set_invite_sent(migrator_engine, agency, joint, datetime.now(UTC) - LONG_AGO)
    for role in ("landlord", "tenant"):
        r = await client.post(
            "/api/v1/members/invite",
            json={"email": "someone@example.com", "full_name": "Some One", "role": role},
            headers=h,
        )
        assert (r.status_code, r.json()["detail"]) == (403, NO_INVITE_IN_OWN_WORKSPACE), role
    assert idp.users == {}
    resent = await client.post(f"/api/v1/members/{joint}/resend-invite", headers=h)
    assert (resent.status_code, resent.json()) == (200, {"email_sent": True})
    assert [e.to for e in outbox.of_type("access.invite")] == [email]
    assert (await client.delete(f"/api/v1/members/{joint}", headers=h)).status_code == 204
    # The owner's own row has no actions, and there is no team to leave.
    own = await client.delete(f"/api/v1/members/{who['membership']}", headers=h)
    assert own.status_code == 403


async def test_change_role_swaps_the_membership(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    user, staff, _ = await _member(migrator_engine, who["agency"], "agency_staff")
    url = f"/api/v1/members/{staff}/role"
    same = await client.post(url, json={"role": "agency_staff"}, headers=h)
    assert (same.status_code, same.json()["detail"]) == (409, SAME_ROLE_MESSAGE)
    made = await client.post(url, json={"role": "agency_admin"}, headers=h)
    assert made.status_code == 200, made.text
    new = made.json()
    assert (new["role"], new["state"], new["user_id"]) == ("agency_admin", "active", str(user))
    assert new["membership_id"] != str(staff)
    stale = await client.post(url, json={"role": "agency_admin"}, headers=h)
    assert stale.status_code == 404  # the old membership has ended
    back = await client.post(
        f"/api/v1/members/{new['membership_id']}/role", json={"role": "agency_staff"}, headers=h
    )
    assert (back.status_code, back.json()["membership_id"]) == (200, str(staff))
    changes = await audit_rows(migrator_engine, who["agency"], "member.role_change")
    assert [(c["metadata"]["from"], c["metadata"]["to"]) for c in changes] == [
        ("agency_staff", "agency_admin"),
        ("agency_admin", "agency_staff"),
    ]
    assert (changes[0]["target_id"], changes[0]["metadata"]["membership_id"]) == (
        str(staff),
        new["membership_id"],
    )
    # One team role at a time: only one of the two rows is ever live.
    team = (await client.get("/api/v1/people", params={"group": "team"})).json()["items"]
    assert [r["role"] for r in team if r["user_id"] == str(user)] == ["agency_staff"]
    _, landlord, _ = await _member(migrator_engine, who["agency"], "landlord")
    r = await client.post(
        f"/api/v1/members/{landlord}/role", json={"role": "agency_staff"}, headers=h
    )
    assert (r.status_code, r.json()["detail"]) == (409, ROLE_NOT_ACTIVE_MESSAGE)
    _, invited, _ = await _member(migrator_engine, who["agency"], "agency_staff", "pending")
    r = await client.post(
        f"/api/v1/members/{invited}/role", json={"role": "agency_admin"}, headers=h
    )
    assert (r.status_code, r.json()["detail"]) == (409, ROLE_NOT_ACTIVE_MESSAGE)
    bad = await client.post(url, json={"role": "landlord"}, headers=h)
    assert bad.status_code == 422
    # A membership of another agency is not found, whoever holds it.
    elsewhere = await create_agency(migrator_engine)
    _, foreign, _ = await _member(migrator_engine, elsewhere, "agency_staff")
    own_elsewhere = await create_membership(migrator_engine, elsewhere, who["user"], "agency_staff")
    for membership in (foreign, own_elsewhere):
        r = await client.post(
            f"/api/v1/members/{membership}/role", json={"role": "agency_admin"}, headers=h
        )
        assert r.status_code == 404
        assert (
            await client.post(f"/api/v1/members/{membership}/restore", headers=h)
        ).status_code == 404


async def test_the_last_admin_cannot_step_down_or_leave(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    own = f"/api/v1/members/{who['membership']}"
    down = await client.post(f"{own}/role", json={"role": "agency_staff"}, headers=h)
    assert (down.status_code, down.json()["detail"]) == (409, LAST_ADMIN_MESSAGE)
    here = {"workspace_id": str(who["agency"])}
    leave = await client.post(LEAVE, json=here, headers=h)
    assert (leave.status_code, leave.json()["detail"]) == (409, LAST_ADMIN_MESSAGE)
    # An invited admin is not an active one.
    await _member(migrator_engine, who["agency"], "agency_admin", "pending")
    leave = await client.post(LEAVE, json=here, headers=h)
    assert leave.status_code == 409
    await _member(migrator_engine, who["agency"], "agency_admin")
    assert (await client.post(LEAVE, json=here)).status_code == 403  # no CSRF token
    assert (await client.post(LEAVE, json=here, headers=h)).status_code == 204
    after = await me(client)
    assert after["memberships"] == [] and after["role_lost"] is True
    left = await audit_rows(migrator_engine, who["agency"], "member.leave")
    assert [a["target_id"] for a in left] == [str(who["membership"])]


async def test_two_admins_cannot_demote_each_other_at_the_same_moment(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 12, section 12: the count of admins is read again under the agency lock, so one
    of two crossing requests is refused and the agency keeps an admin."""
    first = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    second = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", first["agency"])
    body = {"role": "agency_staff"}
    results = await asyncio.gather(
        client.post(
            f"/api/v1/members/{second['membership']}/role", json=body, headers=first["headers"]
        ),
        client.post(
            f"/api/v1/members/{first['membership']}/role", json=body, headers=second["headers"]
        ),
    )
    # The one that waited finds either the last admin, or that it is no longer an admin.
    assert sorted(r.status_code for r in results)[0] == 200
    assert sorted(r.status_code for r in results)[1] in (403, 409)
    changes = await audit_rows(migrator_engine, first["agency"], "member.role_change")
    assert len(changes) == 1


async def test_two_admins_cannot_both_leave(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    first = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    second = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", first["agency"])
    here = {"workspace_id": str(first["agency"])}
    results = await asyncio.gather(
        client.post(LEAVE, json=here, headers=first["headers"]),
        client.post(LEAVE, json=here, headers=second["headers"]),
    )
    assert sorted(r.status_code for r in results) == [204, 409]
    assert len(await audit_rows(migrator_engine, first["agency"], "member.leave")) == 1


@pytest.mark.parametrize("role", ["landlord", "tenant", "owner_landlord"])
async def test_only_team_members_can_leave(
    role: str,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as(role, client, cognito, idp, migrator_engine)
    r = await client.post(LEAVE, json={"workspace_id": str(who["agency"])}, headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, NOT_TEAM_MESSAGE)


async def test_staff_can_leave(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_staff", client, cognito, idp, migrator_engine)
    left = await client.post(LEAVE, json={"workspace_id": str(who["agency"])}, headers=h)
    assert left.status_code == 204
    assert (await me(client))["memberships"] == []


async def test_leave_is_refused_when_another_workspace_is_open(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 12, D61. The page says "Leave Agency A?"; in another tab the person has switched
    to Agency B. Leave acts on the session's open workspace, so without this check it would
    remove the access to B and the page would say A."""
    who, h = await _as("agency_staff", client, cognito, idp, migrator_engine)
    other = await create_agency(migrator_engine)
    second = await create_membership(migrator_engine, other, who["user"], "agency_staff")
    switched = await client.post(
        "/api/v1/auth/switch-membership", json={"membership_id": str(second)}, headers=h
    )
    assert switched.status_code == 204, switched.text
    # The first tab still shows the first workspace.
    r = await client.post(LEAVE, json={"workspace_id": str(who["agency"])}, headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, OTHER_WORKSPACE_MESSAGE)
    assert r.json()["detail"] == (
        "You are now in a different workspace. Reload the page and try again."
    )
    assert {m["id"] for m in (await me(client))["memberships"]} == {
        str(who["membership"]),
        str(second),
    }
    for agency in (who["agency"], other):
        assert await audit_rows(migrator_engine, agency, "member.leave") == []
    # The id is required: a request that does not say which workspace it means is refused.
    assert (await client.post(LEAVE, headers=h)).status_code == 422
    assert (await client.post(LEAVE, json={}, headers=h)).status_code == 422
    # Saying the workspace that is open leaves it, and only it.
    assert (
        await client.post(LEAVE, json={"workspace_id": str(other)}, headers=h)
    ).status_code == 204
    assert [m["id"] for m in (await me(client))["memberships"]] == [str(who["membership"])]


async def test_cancel_invite_never_removes_a_person_who_has_accepted(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 12, D62. Cancel invite and Remove access are one route. The row on the page read
    "Invited"; the person accepted a minute ago. Cancelling must not take their access."""
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    _, waiting, _ = await _member(migrator_engine, who["agency"], "landlord", "pending")
    _, joined, _ = await _member(migrator_engine, who["agency"], "landlord")
    cancel = {"expect": "pending"}
    r = await client.delete(f"/api/v1/members/{joined}", params=cancel, headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, ALREADY_ACCEPTED_MESSAGE)
    assert r.json()["detail"] == "This person has already accepted. Use Remove access."
    assert await audit_rows(migrator_engine, who["agency"], "member.remove") == []
    people = (await client.get("/api/v1/people", params={"group": "landlords"})).json()
    assert {(p["membership_id"], p["state"]) for p in people["items"]} == {
        (str(waiting), "invited"),
        (str(joined), "active"),
    }
    # An invite that still waits is cancelled as before.
    assert (
        await client.delete(f"/api/v1/members/{waiting}", params=cancel, headers=h)
    ).status_code == 204
    # Remove access is its own, deliberate action: no expectation, and it still works.
    assert (await client.delete(f"/api/v1/members/{joined}", headers=h)).status_code == 204
    removed = await audit_rows(migrator_engine, who["agency"], "member.remove")
    assert [a["target_id"] for a in removed] == [str(waiting), str(joined)]
    # Only the one expectation exists.
    bad = await client.delete(f"/api/v1/members/{joined}", params={"expect": "active"}, headers=h)
    assert bad.status_code == 422


async def test_resend_all_pending_sends_skips_and_counts(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    agency: UUID = who["agency"]
    old = datetime.now(UTC) - LONG_AGO
    _, expired, expired_email = await _member(migrator_engine, agency, "landlord", "pending")
    _, fresh, _ = await _member(migrator_engine, agency, "landlord", "pending")
    _, never, _ = await _member(migrator_engine, agency, "landlord", "pending")
    _, unseen, unseen_email = await _member(
        migrator_engine, agency, "landlord", "pending", signed_in=False
    )
    await _member(migrator_engine, agency, "landlord")  # active: not touched
    _, team_invite, _ = await _member(migrator_engine, agency, "agency_staff", "pending")
    for membership in (expired, unseen, team_invite):
        await set_invite_sent(migrator_engine, agency, membership, old)
    await set_invite_sent(migrator_engine, agency, never, None)
    url, body = "/api/v1/members/resend-pending", {"group": "landlords"}
    r = await client.post(url, json=body, headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"sent": 2, "skipped": 1, "failed": 0}
    assert [e.to for e in outbox.of_type("access.invite")] == [expired_email]
    assert idp.invites_resent == [unseen_email]
    summary = await audit_rows(migrator_engine, agency, "member.resend_pending")
    assert summary[0]["metadata"] == {
        "group": "landlords",
        "sent_count": 2,
        "skipped": 1,
        "failed": 0,
    }
    assert len(await audit_rows(migrator_engine, agency, "member.resend_invite")) == 2
    again = await client.post(url, json=body, headers=h)
    assert again.json() == {"sent": 0, "skipped": 3, "failed": 0}
    assert (await client.post(url, json={"group": "everyone"}, headers=h)).status_code == 422


async def test_resend_all_pending_stops_at_the_daily_cap_and_reports_failures(
    app: FastAPI,
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    agency: UUID = who["agency"]
    old = datetime.now(UTC) - LONG_AGO
    for days in (3, 2, 1):  # oldest first is the order they are sent in
        _, membership, _ = await _member(migrator_engine, agency, "tenant", "pending")
        await set_invite_sent(migrator_engine, agency, membership, old - timedelta(days=days))
    app.state.settings.invite_daily_cap = 2
    outbox.fail_next = 1
    r = await client.post("/api/v1/members/resend-pending", json={"group": "tenants"}, headers=h)
    # Two fit under the cap; one of those two could not be handed to the email sender.
    assert r.json() == {"sent": 1, "skipped": 0, "failed": 2}
    assert len(outbox.of_type("access.invite")) == 1


async def test_the_person_page_shows_access_and_its_history(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    invited = await client.post(
        "/api/v1/members/invite",
        json={
            "email": f"nora-{uuid.uuid4().hex[:8]}@example.com",
            "full_name": "Nora New",
            "role": "landlord",
        },
        headers=h,
    )
    membership, user = invited.json()["membership_id"], invited.json()["user_id"]
    assert (await client.delete(f"/api/v1/members/{membership}", headers=h)).status_code == 204
    person = (await client.get(f"/api/v1/people/{user}")).json()
    [access] = person["access"]
    assert (access["membership_id"], access["role"], access["state"]) == (
        membership,
        "landlord",
        "removed",
    )
    assert access["invited_at"] is None and access["since"] is not None
    assert [(e["action"], e["by_name"], e["role"]) for e in person["history"]] == [
        ("member.remove", "Test User", None),
        ("member.invite", "Test User", None),
    ]
    # A role change is told with the new role, on the page of the person it happened to.
    colleague, staff, _ = await _member(migrator_engine, who["agency"], "agency_staff")
    made = await client.post(
        f"/api/v1/members/{staff}/role", json={"role": "agency_admin"}, headers=h
    )
    assert made.status_code == 200
    page = (await client.get(f"/api/v1/people/{colleague}")).json()
    # The old role was replaced, not lost: it is in the history only (spec 12, D82).
    assert [(a["role"], a["state"]) for a in page["access"]] == [("agency_admin", "active")]
    assert [(e["action"], e["role"]) for e in page["history"]] == [
        ("member.role_change", "agency_admin")
    ]
    # Another person's history is not mixed in.
    assert len((await client.get(f"/api/v1/people/{user}")).json()["history"]) == 2


async def test_a_role_replaced_by_a_role_change_is_not_listed_as_access_removed(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """Spec 12, D82: a change of role is not a loss of access, and nothing offers to restore
    the old role. Access that is then removed is listed once, in the role that was lost."""
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    user, staff, _ = await _member(migrator_engine, who["agency"], "agency_staff")

    async def removed() -> list[tuple[str, str]]:
        params = {"group": "team", "state": "removed"}
        body = (await client.get("/api/v1/people", params=params)).json()
        assert body["total"] == len(body["items"])
        return [(r["membership_id"], r["role"]) for r in body["items"]]

    async def access() -> list[tuple[str, str]]:
        page = (await client.get(f"/api/v1/people/{user}")).json()
        return [(a["role"], a["state"]) for a in page["access"]]

    made = await client.post(
        f"/api/v1/members/{staff}/role", json={"role": "agency_admin"}, headers=h
    )
    admin = made.json()["membership_id"]
    assert await removed() == []
    assert await access() == [("agency_admin", "active")]

    assert (await client.delete(f"/api/v1/members/{admin}", headers=h)).status_code == 204
    assert await removed() == [(admin, "agency_admin")]
    assert await access() == [("agency_admin", "removed")]
    history = (await client.get(f"/api/v1/people/{user}")).json()["history"]
    assert [e["action"] for e in history] == ["member.remove", "member.role_change"]

    # A role that was really removed is still listed, whatever other people did.
    _, plain, _ = await _member(migrator_engine, who["agency"], "agency_staff")
    assert (await client.delete(f"/api/v1/members/{plain}", headers=h)).status_code == 204
    assert (str(plain), "agency_staff") in await removed()


async def test_history_says_added_then_invited_then_resent(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    body = {
        "email": f"nell-{uuid.uuid4().hex[:8]}@example.com",
        "full_name": "Nell New",
        "role": "landlord",
        "send_invite": False,
    }
    added = (await client.post("/api/v1/members/invite", json=body, headers=h)).json()
    membership, user = added["membership_id"], added["user_id"]

    async def history() -> list[str]:
        page = (await client.get(f"/api/v1/people/{user}")).json()
        return [e["action"] for e in page["history"]]

    async def send() -> None:
        r = await client.post(f"/api/v1/members/{membership}/resend-invite", headers=h)
        assert r.status_code == 200, r.text
        await set_invite_sent(  # past the ten minutes
            migrator_engine, who["agency"], UUID(membership), datetime.now(UTC) - timedelta(hours=1)
        )

    assert await history() == ["member.add"]
    await send()
    assert await history() == ["member.invite", "member.add"]
    await send()
    assert await history() == ["member.resend_invite", "member.invite", "member.add"]


async def test_adding_the_same_person_twice_is_one_step_of_history(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    """The second add does nothing, so it is no "Invited", and the first real invite still is."""
    _, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    body = {
        "email": f"twice-{uuid.uuid4().hex[:8]}@example.com",
        "full_name": "Tess Twice",
        "role": "landlord",
        "send_invite": False,
    }
    added = (await client.post("/api/v1/members/invite", json=body, headers=h)).json()
    again = await client.post("/api/v1/members/invite", json=body, headers=h)
    assert again.status_code == 201, again.text

    async def history() -> list[str]:
        page = (await client.get(f"/api/v1/people/{added['user_id']}")).json()
        return [e["action"] for e in page["history"]]

    assert await history() == ["member.add"]
    membership = added["membership_id"]
    r = await client.post(f"/api/v1/members/{membership}/resend-invite", headers=h)
    assert r.status_code == 200, r.text
    assert await history() == ["member.invite", "member.add"]


async def test_resending_a_cancelled_invite_says_it_is_no_longer_there(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    _, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    body = {
        "email": f"gone-{uuid.uuid4().hex[:8]}@example.com",
        "full_name": "Gwen Gone",
        "role": "landlord",
    }
    m = (await client.post("/api/v1/members/invite", json=body, headers=h)).json()["membership_id"]
    assert (await client.delete(f"/api/v1/members/{m}", headers=h)).status_code == 204
    r = await client.post(f"/api/v1/members/{m}/resend-invite", headers=h)
    assert r.status_code == 404
    assert r.json()["detail"] == (
        "This invite or access is no longer there. It may have been cancelled or removed."
    )


async def test_the_last_admin_refusal_has_one_wording(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> None:
    who, h = await _as("agency_admin", client, cognito, idp, migrator_engine)
    page = (await client.get("/api/v1/people", params={"group": "team"})).json()
    [own] = [r["membership_id"] for r in page["items"] if r["is_you"]]
    r = await client.delete(f"/api/v1/members/{own}", headers=h)
    assert (r.status_code, r.json()["detail"]) == (409, LAST_ADMIN_MESSAGE)
