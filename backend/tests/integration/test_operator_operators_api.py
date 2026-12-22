"""Spec 12, D36: operators add and remove operators; never themselves, never the last."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.platform.service import refusal
from tests.auth_helpers import login_as, login_as_operator
from tests.factories import create_user, operator_audit_rows, set_last_login
from tests.fakes import FakeEmailSender
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
BASE = "/api/v1/operator/operators"
REASON = "Joining the support team this week"


async def test_add_list_and_remove(
    client: AsyncClient, cognito: FakeCognito, outbox: FakeEmailSender, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    h = {"X-CSRF-Token": operator["csrf"]}
    email = f"new-op-{uuid.uuid4().hex[:8]}@example.com"
    unknown = await client.post(BASE, json={"email": email, "reason": REASON}, headers=h)
    assert (unknown.status_code, unknown.json()["detail"]) == (
        409,
        "No account uses this email. The person must sign in once first.",
    )
    sub = f"sub-{uuid.uuid4()}"
    person = await create_user(migrator_engine, email=email, sub=sub, full_name="Nia New")
    never = await client.post(BASE, json={"email": email, "reason": REASON}, headers=h)
    assert never.status_code == 409  # an account that has never signed in
    await set_last_login(migrator_engine, person)
    assert (
        await client.post(BASE, json={"email": email, "reason": "short"}, headers=h)
    ).status_code == 422
    assert (await client.post(BASE, json={"email": email, "reason": REASON})).status_code == 403
    added = await client.post(BASE, json={"email": email.upper(), "reason": REASON}, headers=h)
    assert added.status_code == 201, added.text
    rows = {o["email"]: o for o in added.json()}
    assert (rows[email]["full_name"], rows[email]["granted_by"], rows[email]["is_you"]) == (
        "Nia New",
        "Olive Operator",
        False,
    )
    assert rows[operator["email"]]["is_you"] is True
    assert rows[operator["email"]]["granted_by"] == "Command line"
    assert (await client.get(BASE)).json() == added.json()
    assert [e.to for e in outbox.of_type("operator.granted")] == [email]
    twice = await client.post(BASE, json={"email": email, "reason": REASON}, headers=h)
    assert (twice.status_code, twice.json()["detail"]) == (
        409,
        "This person is already an operator.",
    )
    yourself = await client.post(
        f"{BASE}/{operator['user']}/remove", json={"reason": REASON}, headers=h
    )
    assert (yourself.status_code, yourself.json()["detail"]) == (409, "You cannot remove yourself.")
    removed = await client.post(f"{BASE}/{person}/remove", json={"reason": REASON}, headers=h)
    assert removed.status_code == 200
    assert email not in {o["email"] for o in removed.json()}
    assert [e.to for e in outbox.of_type("operator.revoked")] == [email]
    audited = [
        (a["action"], a["target_type"], a["target_id"], list(a["metadata"]))
        for a in await operator_audit_rows(migrator_engine, operator["user"])
        if a["action"].startswith("operator.")
    ]
    assert audited == [
        ("operator.grant", "user", str(person), ["action_id"]),
        ("operator.revoke", "user", str(person), ["action_id"]),
    ]
    gone = await client.post(f"{BASE}/{person}/remove", json={"reason": REASON}, headers=h)
    assert gone.status_code == 404
    # Removal ends the access at once: the removed person's next request is refused.
    assert (
        await login_as(client, cognito, sub=sub, email=email, name="Nia New")
    ).status_code == 302
    assert (await client.get(BASE)).status_code == 403


async def test_a_new_operator_can_use_the_console_at_once(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> None:
    operator = await login_as_operator(client, cognito, migrator_engine)
    email, sub = f"new-op-{uuid.uuid4().hex[:8]}@example.com", f"sub-{uuid.uuid4()}"
    person = await create_user(migrator_engine, email=email, sub=sub, full_name="Nia New")
    await set_last_login(migrator_engine, person)
    added = await client.post(
        BASE, json={"email": email, "reason": REASON}, headers={"X-CSRF-Token": operator["csrf"]}
    )
    assert added.status_code == 201
    assert (
        await login_as(client, cognito, sub=sub, email=email, name="Nia New")
    ).status_code == 302
    mine = {o["email"]: o for o in (await client.get(BASE)).json()}
    assert mine[email]["is_you"] is True and mine[operator["email"]]["is_you"] is False


def test_the_last_operator_message_is_mapped() -> None:
    """The shared test database always holds several operators, so the refusal itself is
    pinned in the function's text (migration 0024) and its message here."""
    answer = refusal("last_operator")
    assert (answer.status, answer.detail) == (409, "The last operator cannot be removed.")
