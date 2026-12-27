from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine

from app.viewings.rules import london_today
from tests.factories import audit_rows, create_self_managed_workspace, create_user
from tests.fakes import FakeIdentityProvider
from tests.integration.test_conversations_api import _world
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
TODAY = london_today()
NOTE = "Handed in at the office"


def _notice(**changes: Any) -> dict[str, Any]:
    return {
        "given_by": "tenant",
        "given_on": TODAY.isoformat(),
        "last_day": (TODAY + timedelta(days=30)).isoformat(),
        "note": NOTE,
    } | changes


async def test_recording_a_notice_schedules_the_end_and_withdrawing_cancels_it(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}"
    r = await client.post(f"{url}/notice", headers=w["staff"], json=_notice())
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["notice"]["given_by"] == "tenant" and out["notice"]["note"] == NOTE
    assert out["last_day"] == (TODAY + timedelta(days=30)).isoformat()
    tenancy = (await client.get(url, headers=w["staff"])).json()
    assert (tenancy["status"], tenancy["end_reason"]) == ("active", "notice_given")
    assert tenancy["renewal_state"] == "ending"

    # Tenants and landlords read the notice.
    for h in (w["tenant_h"], w["landlord_h"]):
        seen = (await client.get(f"{url}/move-out", headers=h)).json()
        assert seen["notice"]["last_day"] == out["notice"]["last_day"]
        assert seen["can_record_notice"] is False

    twice = await client.post(f"{url}/notice", headers=w["staff"], json=_notice())
    assert (twice.status_code, twice.json()["detail"]) == (
        409,
        "This tenancy already has a notice. Withdraw it first.",
    )
    r = await client.post(
        f"{url}/notice/withdraw", headers=w["staff"], json={"reason": "Tenant stays"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["notice"] is None
    tenancy = (await client.get(url, headers=w["staff"])).json()
    assert (tenancy["ended_on"], tenancy["end_reason"]) == (None, None)
    # Withdrawn notices stay listed, dates only, for everyone who reads the move-out.
    for h in (w["staff"], w["tenant_h"], w["landlord_h"]):
        seen = (await client.get(f"{url}/move-out", headers=h)).json()
        assert seen["withdrawn_notices"] == [
            {
                "given_on": TODAY.isoformat(),
                "last_day": (TODAY + timedelta(days=30)).isoformat(),
                "withdrawn_on": TODAY.isoformat(),
                "replaced": False,
            }
        ]
        assert "Tenant stays" not in str(seen) and NOTE not in str(seen)

    rows = await audit_rows(migrator_engine, w["agency"], "move_out.notice")
    assert rows[0]["metadata"]["given_by"] == "tenant"
    assert NOTE not in str(rows[0]["metadata"])
    [withdrawn] = await audit_rows(migrator_engine, w["agency"], "move_out.notice_withdraw")
    assert "Tenant stays" not in str(withdrawn["metadata"])


async def test_a_notice_whose_last_day_has_passed_ends_the_tenancy_now(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}"
    r = await client.post(
        f"{url}/notice", headers=w["staff"], json=_notice(last_day=TODAY.isoformat())
    )
    assert r.status_code == 201, r.text
    assert (await client.get(url, headers=w["staff"])).json()["status"] == "ended"
    r = await client.post(f"{url}/notice/withdraw", headers=w["staff"], json={"reason": "Late"})
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "A notice cannot be withdrawn after the tenancy has ended",
    )


async def test_notice_rules(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}/notice"
    cases: list[tuple[dict[str, Any], str, str]] = [
        ({"given_by": "neighbour"}, "given_by", "Choose who gave notice"),
        ({"given_on": None}, "given_on", "Enter the date the notice was given"),
        (
            {"given_on": (TODAY + timedelta(days=1)).isoformat()},
            "given_on",
            "A notice cannot be dated in the future",
        ),
        ({"last_day": None}, "last_day", "Enter the last day the notice gives"),
        (
            {"last_day": (TODAY - timedelta(days=1)).isoformat()},
            "last_day",
            "The last day cannot be before the notice was given",
        ),
        ({"note": "N" * 501}, "note", "Enter up to 500 characters"),
        ({"note": "a\x00b"}, "note", "Remove any control characters"),
    ]
    for changes, field, message in cases:
        r = await client.post(url, headers=w["staff"], json=_notice(**changes))
        assert r.status_code == 422, (changes, r.text)
        [error] = r.json()["errors"]
        assert (error["loc"][-1], error["msg"]) == (field, message)
    for h in (w["tenant_h"], w["landlord_h"]):
        assert (await client.post(url, headers=h, json=_notice())).status_code == 403
    r = await client.post(
        f"/api/v1/tenancies/{w['tenancy']}/notice/withdraw",
        headers=w["staff"],
        json={"reason": "x"},
    )
    assert (r.status_code, r.json()["detail"]) == (409, "This tenancy has no notice to withdraw")


async def test_a_self_managed_workspace_has_no_agency_to_give_notice(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    from tests.auth_helpers import bearer_for_role
    from tests.factories import create_property, create_tenancy

    owner = await create_user(migrator_engine)
    workspace, _ = await create_self_managed_workspace(migrator_engine, owner)
    tenancy = await create_tenancy(
        migrator_engine,
        workspace,
        await create_property(migrator_engine, workspace),
        status="active",
    )
    h = (await bearer_for_role(issuer, idp, migrator_engine, "owner_landlord", workspace, owner))[
        "headers"
    ]
    r = await client.post(
        f"/api/v1/tenancies/{tenancy}/notice", headers=h, json=_notice(given_by="agency")
    )
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Choose who gave notice"


async def test_a_notice_reaching_into_a_later_tenancy_is_refused_and_not_kept(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    from tests.factories import create_tenancy

    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}"
    r = await client.post(
        f"{url}/end",
        headers=w["staff"],
        json={"ended_on": (TODAY + timedelta(days=10)).isoformat(), "end_reason": "other"},
    )
    assert r.status_code == 200, r.text
    await create_tenancy(
        migrator_engine,
        w["agency"],
        w["property"],
        status="active",
        start_date=TODAY + timedelta(days=11),
    )
    r = await client.post(f"{url}/notice", headers=w["staff"], json=_notice())
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Another tenancy on this property starts by then. Choose an earlier last day.",
    )
    seen = (await client.get(f"{url}/move-out", headers=w["staff"])).json()
    assert seen["notice"] is None


async def test_the_end_form_replaces_a_notice_naming_another_last_day(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Spec 9, D27: the notice and the scheduled end never disagree."""
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}"
    assert (
        await client.post(f"{url}/notice", headers=w["staff"], json=_notice())
    ).status_code == 201
    # The same day and reason again: nothing changes, the notice stays.
    same = (TODAY + timedelta(days=30)).isoformat()
    r = await client.post(
        f"{url}/end", headers=w["staff"], json={"ended_on": same, "end_reason": "notice_given"}
    )
    assert r.status_code == 200, r.text
    assert (await client.get(f"{url}/move-out", headers=w["staff"])).json()["notice"] is not None

    changed = (TODAY + timedelta(days=40)).isoformat()
    r = await client.post(
        f"{url}/end", headers=w["staff"], json={"ended_on": changed, "end_reason": "surrender"}
    )
    assert r.status_code == 200, r.text
    out = (await client.get(f"{url}/move-out", headers=w["staff"])).json()
    assert out["notice"] is None and out["can_record_notice"] is True
    assert (out["last_day"], out["end_reason"]) == (changed, "surrender")
    # Nobody withdrew it: the notice stays as evidence, and people hear what happened.
    assert [(n["last_day"], n["replaced"]) for n in out["withdrawn_notices"]] == [(same, True)]
    for who, link in (
        ("tenant_h", "/tenancy?section=move-out"),
        ("landlord_h", f"/tenancies/{w['tenancy']}?section=move-out"),
    ):
        told = (await client.get("/api/v1/notifications", headers=w[who])).json()["items"]
        assert [n["type"] for n in told] == [
            "tenancy.last_day_changed",
            "tenancy.notice_recorded",
        ]
        assert told[0]["link"] == link
        assert told[0]["title"].startswith("The last day of the tenancy at ")
    r = await client.post(f"{url}/notice/withdraw", headers=w["staff"], json={"reason": "Wrong"})
    assert (r.status_code, r.json()["detail"]) == (409, "This tenancy has no notice to withdraw")
    [row] = await audit_rows(migrator_engine, w["agency"], "move_out.notice_replace")
    assert row["metadata"]["by_end_form"] is True

    # Cancelling the last day with the End form withdraws a new notice too, and tells people.
    assert (
        await client.post(f"{url}/notice", headers=w["staff"], json=_notice())
    ).status_code == 201
    r = await client.delete(f"{url}/end", headers=w["staff"])
    assert r.status_code == 200, r.text
    assert (r.json()["ended_on"], r.json()["end_reason"]) == (None, None)
    out = (await client.get(f"{url}/move-out", headers=w["staff"])).json()
    assert out["notice"] is None
    assert len(await audit_rows(migrator_engine, w["agency"], "move_out.notice_withdraw")) == 1
    titles = (await client.get("/api/v1/notifications", headers=w["tenant_h"])).json()["items"]
    assert sum("withdrawn" in t["title"] for t in titles) == 1

    r = await client.post(f"{url}/notice", headers=w["staff"], json=_notice())
    assert r.status_code == 201
    r = await client.post(f"{url}/notice/withdraw", headers=w["staff"], json={"reason": "  "})
    assert r.status_code == 422 and r.json()["errors"][0]["msg"] == "Give a reason"


async def test_a_notice_last_day_is_at_most_two_years_ahead(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    w = await _world(issuer, idp, migrator_engine)
    url = f"/api/v1/tenancies/{w['tenancy']}/notice"
    far = TODAY.replace(year=TODAY.year + 2) + timedelta(days=1)
    r = await client.post(url, headers=w["staff"], json=_notice(last_day=far.isoformat()))
    assert r.status_code == 422, r.text
    [error] = r.json()["errors"]
    assert (error["loc"][-1], error["msg"]) == (
        "last_day",
        "The last day cannot be more than 2 years ahead",
    )
    edge = far - timedelta(days=1)
    r = await client.post(url, headers=w["staff"], json=_notice(last_day=edge.isoformat()))
    assert r.status_code == 201, r.text
