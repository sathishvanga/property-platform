"""Spec 12, D38: "why can this person not get in", by exact email, audited by user id."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.platform.service import SUSPENDED_WORKSPACE_MESSAGE
from tests.auth_helpers import login_as_operator
from tests.factories import (
    create_agency,
    create_membership,
    create_self_managed_workspace,
    create_user,
    operator_audit_rows,
    set_invite_sent,
    set_last_login,
    set_workspace_state,
)
from tests.fakes import FakeEmailSender, FakeIdentityProvider
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/operator"
LOOKUP = f"{BASE}/accounts/lookup"
LONG_AGO = timedelta(days=9)


async def test_lookup_is_exact_restricted_and_audited_by_id(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    email = f"stuck-{uuid.uuid4().hex[:8]}@example.com"
    person = await create_user(migrator_engine, email=email, full_name="Sol Stuck")
    await set_last_login(migrator_engine, person)
    agency = await create_agency(migrator_engine, "Lookup Lettings")
    expired = await create_membership(migrator_engine, agency, person, "landlord", status="pending")
    await set_invite_sent(migrator_engine, agency, expired, datetime.now(UTC) - LONG_AGO)
    never = await create_membership(migrator_engine, agency, person, "tenant", status="pending")
    await set_invite_sent(migrator_engine, agency, never, None)
    closed = await create_agency(migrator_engine, "Closed Lettings")
    await create_membership(migrator_engine, closed, person, "tenant")
    await set_workspace_state(migrator_engine, closed, status="suspended")
    owner = await create_user(migrator_engine, full_name="Olga Owner")
    private, _ = await create_self_managed_workspace(migrator_engine, owner, name="Olga's flats")
    await create_membership(migrator_engine, private, person, "tenant", status="removed")

    assert (await client.post(LOOKUP, json={"email": email})).status_code == 403  # no CSRF token
    for bad in ({"email": email[:-4]}, {"email": email, "q": "x"}, {}):
        # Not an email address: there is no partial match and nothing else to send.
        assert (await client.post(LOOKUP, json=bad, headers=h)).status_code == 422, bad
    missing = await client.post(LOOKUP, json={"email": "x" + email}, headers=h)
    assert missing.json() == {
        "found": False,
        "user_id": None,
        "full_name": None,
        "last_sign_in_at": None,
        "erased": False,
        "memberships": [],
    }
    found = (await client.post(LOOKUP, json={"email": email.upper()}, headers=h)).json()
    assert (found["found"], found["user_id"], found["full_name"]) == (
        True,
        str(person),
        "Sol Stuck",
    )
    assert found["last_sign_in_at"] is not None and found["erased"] is False
    by_role = {(m["workspace_name"], m["role"]): m for m in found["memberships"]}
    waiting = by_role[("Lookup Lettings", "landlord")]
    assert (waiting["state"], waiting["can_resend"], waiting["workspace_kind"]) == (
        "invite_expired",
        True,
        "agency",
    )
    assert waiting["invited_at"] == waiting["since"] and waiting["invite_expires_at"] is not None
    # Added without an invite: the workspace has not sent one, so there is none to send again.
    assert (
        by_role[("Lookup Lettings", "tenant")]["state"],
        by_role[("Lookup Lettings", "tenant")]["can_resend"],
    ) == ("not_invited", False)
    shut = by_role[("Closed Lettings", "tenant")]
    assert (shut["workspace_status"], shut["state"], shut["can_resend"]) == (
        "suspended",
        "active",
        False,
    )
    # A tenant sees a private landlord's workspace by the name on its listings, never by the
    # private name its owner gave it.
    assert ("Private landlord", "tenant") in by_role and "Olga" not in str(found)
    assert by_role[("Private landlord", "tenant")]["state"] == "removed"
    assert set(found) == {
        "found",
        "user_id",
        "full_name",
        "last_sign_in_at",
        "erased",
        "memberships",
    }
    lookups = await operator_audit_rows(
        migrator_engine, operator["user"], "operator.account_lookup"
    )
    assert [(a["target_type"], a["target_id"], a["metadata"]) for a in lookups] == [
        (None, None, {"found": False}),
        ("user", str(person), {}),
    ]
    assert email not in str(lookups)  # the email is never written to the audit log

    resend = f"{BASE}/memberships/{expired}/resend-invite"
    assert (await client.post(resend)).status_code == 403  # no CSRF token
    outbox.fail_next = 1
    undelivered = await client.post(resend, headers=h)
    # The invite was renewed but its email did not go, and the answer says so (D63).
    assert (undelivered.status_code, undelivered.json()) == (200, {"email_sent": False})
    await set_invite_sent(migrator_engine, agency, expired, datetime.now(UTC) - timedelta(days=9))
    resent = await client.post(resend, headers=h)
    assert (resent.status_code, resent.json()) == (200, {"email_sent": True})
    assert [e.to for e in outbox.of_type("access.invite")] == [email]
    assert idp.invites_resent == []  # they had signed in before: the platform's own email
    after = (await client.post(LOOKUP, json={"email": email}, headers=h)).json()
    renewed = {m["membership_id"]: m for m in after["memberships"]}[str(expired)]
    assert (renewed["state"], renewed["can_resend"]) == ("invited", True)
    soon = await client.post(resend, headers=h)
    assert (soon.status_code, soon.json()["detail"]) == (
        409,
        "An invite was sent to this person in the last 10 minutes.",
    )
    for membership in (shut["membership_id"], str(never), str(uuid.uuid4())):
        not_waiting = await client.post(f"{BASE}/memberships/{membership}/resend-invite", headers=h)
        assert (not_waiting.status_code, not_waiting.json()["detail"]) == (
            409,
            "This membership is not waiting for an invite.",
        ), membership
    resends = await operator_audit_rows(migrator_engine, operator["user"], "operator.invite_resend")
    # Two resends above: the one whose email did not go, and the one that did.
    assert [(a["target_type"], a["target_id"]) for a in resends] == [
        ("membership", str(expired))
    ] * 2


async def test_an_invite_into_a_suspended_workspace_cannot_be_sent_again(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    outbox: FakeEmailSender,
    migrator_engine: AsyncEngine,
) -> None:
    """The lookup shows the workspace as suspended, which is why the person is stuck. Nobody
    is invited into a suspended workspace (spec 12, D54): the operator reinstates it first,
    and then the invite can be sent again."""
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    email, sub = f"held-{uuid.uuid4().hex[:8]}@example.com", f"sub-{uuid.uuid4()}"
    person = await create_user(migrator_engine, email=email, sub=sub)
    agency = await create_agency(migrator_engine)
    invite = await create_membership(migrator_engine, agency, person, "landlord", status="pending")
    await set_invite_sent(migrator_engine, agency, invite, datetime.now(UTC) - LONG_AGO)
    await set_workspace_state(migrator_engine, agency, status="suspended")
    [row] = (await client.post(LOOKUP, json={"email": email}, headers=h)).json()["memberships"]
    assert (row["state"], row["workspace_status"], row["can_resend"]) == (
        "invite_expired",
        "suspended",
        False,
    )
    refused = await client.post(f"{BASE}/memberships/{invite}/resend-invite", headers=h)
    assert (refused.status_code, refused.json()["detail"]) == (409, SUSPENDED_WORKSPACE_MESSAGE)
    assert idp.invites_resent == [] and outbox.sent == []
    assert (
        await operator_audit_rows(migrator_engine, operator["user"], "operator.invite_resend") == []
    )

    await set_workspace_state(migrator_engine, agency, status="active")
    [row] = (await client.post(LOOKUP, json={"email": email}, headers=h)).json()["memberships"]
    assert (row["workspace_status"], row["can_resend"]) == ("active", True)
    resent = await client.post(f"{BASE}/memberships/{invite}/resend-invite", headers=h)
    assert (resent.status_code, resent.json()) == (200, {"email_sent": True})
    # Never signed in: the provider sends a new temporary password, not the platform.
    assert idp.invites_resent == [email] and outbox.sent == []


async def test_lookups_are_rate_limited(
    app: FastAPI, client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    app.state.settings.rate_limit_account_lookup_per_minute = 1
    app.state.settings.trusted_proxy_hops = 1
    h = h | {"X-Forwarded-For": f"203.0.113.{uuid.uuid4().int % 250}"}  # a fresh client address
    body = {"email": "anyone@example.com"}
    assert (await client.post(LOOKUP, json=body, headers=h)).status_code == 200
    assert (await client.post(LOOKUP, json=body, headers=h)).status_code == 429
