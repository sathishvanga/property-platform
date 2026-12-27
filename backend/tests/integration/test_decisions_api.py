import asyncio
from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_application_person,
    audit_rows,
    create_agency,
    create_application,
    create_application_check,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_user,
    marketplace_row,
    sync_listing,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration
MOVE_IN = date.today() + timedelta(days=45)


async def _world(
    engine: AsyncEngine,
    *,
    authority: str = "landlord",
    jurisdiction: str = "england",
    checks: str = "pending",
) -> dict[str, Any]:
    """An application with a lead (applicant member), a joint applicant and an occupier,
    each with a Right to Rent check, plus optional affordability checks for applicants."""
    agency = await create_agency(engine)
    prop = await create_property(
        engine, agency, approval_authority=authority, jurisdiction=jurisdiction
    )
    landlord = await create_user(engine, full_name="Lorna Landlord")
    await create_membership(engine, agency, landlord, "landlord")
    await create_landlord_link(engine, agency, prop, landlord)
    listing = await create_listing(
        engine, agency, prop, status="published", rent_pence=152000, rent_frequency="monthly"
    )
    lead = await create_user(engine, full_name="Amelia Grant")
    await create_membership(engine, agency, lead, "applicant")
    application = await create_application(
        engine, agency, listing, lead, move_in_date=MOVE_IN, lead_full_name="Amelia Grant"
    )
    async with engine.connect() as conn:
        lead_person = (
            await conn.execute(
                text("SELECT id FROM application_people WHERE application_id = :a"),
                {"a": application},
            )
        ).scalar_one()
    joint = await add_application_person(
        engine,
        agency,
        application,
        kind="joint_applicant",
        full_name="Sam Grant",
        email="sam@example.com",
        employment_status="employed",
    )
    occupier = await add_application_person(
        engine, agency, application, kind="occupier", full_name="Ben Grant"
    )
    for person in (lead_person, joint, occupier):
        await create_application_check(
            engine,
            agency,
            person,
            "right_to_rent",
            status=checks,
            checked_by=landlord if checks != "pending" else None,
        )
    for person in (lead_person, joint):
        await create_application_check(engine, agency, person, "affordability")
    return {
        "agency": agency,
        "property": prop,
        "landlord": landlord,
        "listing": listing,
        "application": application,
        "lead": lead,
        "people": {"lead": lead_person, "joint": joint, "occupier": occupier},
    }


async def _caller(
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    engine: AsyncEngine,
    world: dict[str, Any],
    who: str,
) -> dict[str, str]:
    if who == "landlord":
        caller = await bearer_for_role(
            issuer, idp, engine, "landlord", world["agency"], world["landlord"]
        )
    else:
        caller = await bearer_for_role(issuer, idp, engine, who, world["agency"])
    headers: dict[str, str] = caller["headers"]
    return headers


@pytest.mark.parametrize(
    ("who", "authority", "allowed"),
    [
        ("landlord", "landlord", True),
        ("landlord", "agency", False),
        ("agency_staff", "agency", True),
        ("agency_staff", "landlord", False),
        ("agency_admin", "agency", True),
        ("agency_admin", "landlord", False),
    ],
)
@pytest.mark.parametrize("action", ["approve", "reject"])
async def test_decide_rule_matrix(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
    who: str,
    authority: str,
    allowed: bool,
    action: str,
) -> None:
    world = await _world(migrator_engine, authority=authority, checks="passed")
    h = await _caller(issuer, idp, migrator_engine, world, who)
    body = {"reason": "Income too low for the rent"} if action == "reject" else None
    r = await client.post(
        f"/api/v1/applications/{world['application']}/{action}", headers=h, json=body
    )
    if allowed:
        assert r.status_code == 200, r.text
    else:
        assert r.status_code == 403, r.text
        denied = await audit_rows(migrator_engine, world["agency"], f"application.{action}")
        assert [(d["outcome"], d["metadata"]) for d in denied] == [
            ("denied", {"reason": "approval_authority"})
        ]


async def test_landlord_of_another_property_cannot_see_or_decide(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, checks="passed")
    stranger = await bearer_for_role(issuer, idp, migrator_engine, "landlord", world["agency"])
    r = await client.post(
        f"/api/v1/applications/{world['application']}/approve", headers=stranger["headers"]
    )
    assert r.status_code == 404


async def test_approve_blocked_until_required_checks_pass(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine)
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", world["agency"])
    h = await _caller(issuer, idp, migrator_engine, world, "landlord")
    url = f"/api/v1/applications/{world['application']}/approve"
    blocked = await client.post(url, headers=h)
    assert (blocked.status_code, blocked.json()["detail"]) == (
        409,
        "Right to Rent has not been recorded yet. The agency must record it first.",
    )
    detail = f"/api/v1/applications/{world['application']}"
    assert (await client.get(detail, headers=h)).json()["missing_checks"] == ["Right to Rent"]
    statuses = {"lead": "passed", "joint": "passed", "occupier": "not_required"}
    for name, person in world["people"].items():
        r = await client.put(
            f"/api/v1/applications/{world['application']}/people/{person}/checks/right_to_rent",
            headers=staff["headers"],
            json={"status": statuses[name]},
        )
        assert r.status_code == 200, r.text
    assert (await client.get(detail, headers=h)).json()["missing_checks"] == []
    # Optional affordability checks are still pending: they do not block.
    r = await client.post(url, headers=h)
    assert r.status_code == 200, r.text


async def test_right_to_rent_does_not_block_outside_england(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, jurisdiction="wales")
    h = await _caller(issuer, idp, migrator_engine, world, "landlord")
    r = await client.post(f"/api/v1/applications/{world['application']}/approve", headers=h)
    assert r.status_code == 200, r.text


async def test_approve_creates_draft_tenancy_with_all_joint_applicants(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, checks="passed")
    agency = world["agency"]
    competing = await create_application(
        migrator_engine, agency, world["listing"], await create_user(migrator_engine)
    )
    h = await _caller(issuer, idp, migrator_engine, world, "landlord")
    r = await client.post(f"/api/v1/applications/{world['application']}/approve", headers=h)
    assert r.status_code == 200, r.text
    tenancy_id = r.json()["tenancy_id"]

    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", agency)
    t = (await client.get(f"/api/v1/tenancies/{tenancy_id}", headers=staff["headers"])).json()
    assert (t["status"], t["start_date"], t["end_date"]) == ("draft", MOVE_IN.isoformat(), None)
    assert (t["rent_pence"], t["rent_frequency"], t["notice_period_days"]) == (
        152000,
        "monthly",
        30,
    )
    assert t["application_id"] == str(world["application"])
    tenants = [
        (x["full_name"], x["user_id"], x["is_lead"], x["pending_invite"]) for x in t["tenants"]
    ]
    assert tenants == [
        ("Amelia Grant", str(world["lead"]), True, False),
        ("Sam Grant", None, False, True),  # joint applicant without an account: an invite row
    ]  # the occupier is not a tenant
    async with migrator_engine.connect() as conn:
        listing = (
            await conn.execute(
                text("SELECT status, accepting_applications FROM listings WHERE id = :l"),
                {"l": world["listing"]},
            )
        ).one()
        decided = (
            await conn.execute(
                text("SELECT status, decided_by, decided_at FROM applications WHERE id = :a"),
                {"a": world["application"]},
            )
        ).one()
    assert tuple(listing) == ("published", False)
    assert decided[0] == "approved" and decided[1] == world["landlord"] and decided[2]
    approve = (await audit_rows(migrator_engine, agency, "application.approve"))[-1]
    assert approve["metadata"] == {"tenancy_id": tenancy_id}
    other = await client.get(f"/api/v1/applications/{competing}", headers=staff["headers"])
    assert other.json()["status"] == "submitted"  # stays open until decided
    detail = await client.get(f"/api/v1/applications/{world['application']}", headers=h)
    assert detail.json()["tenancy_id"] == tenancy_id and detail.json()["can_decide"] is False


async def test_approve_stops_the_marketplace_copy_accepting_applications(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, checks="passed")
    await sync_listing(migrator_engine, world["agency"], world["listing"])
    before = await marketplace_row(migrator_engine, world["listing"])
    assert before is not None and before["accepting_applications"] is True
    h = await _caller(issuer, idp, migrator_engine, world, "landlord")
    r = await client.post(f"/api/v1/applications/{world['application']}/approve", headers=h)
    assert r.status_code == 200, r.text
    after = await marketplace_row(migrator_engine, world["listing"])
    assert after is not None and after["accepting_applications"] is False


async def test_concurrent_approve_exactly_one_wins(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, authority="agency", checks="passed")
    a = await _caller(issuer, idp, migrator_engine, world, "agency_staff")
    b = await _caller(issuer, idp, migrator_engine, world, "agency_admin")
    url = f"/api/v1/applications/{world['application']}/approve"
    results = await asyncio.gather(client.post(url, headers=a), client.post(url, headers=b))
    assert sorted(r.status_code for r in results) == [200, 409]
    async with migrator_engine.connect() as conn:
        tenancies = (
            await conn.execute(
                text("SELECT count(*) FROM tenancies WHERE application_id = :a"),
                {"a": world["application"]},
            )
        ).scalar_one()
    assert tenancies == 1


async def test_reject_needs_reason_and_hides_it_from_applicant_and_audit(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, authority="agency")
    staff = await _caller(issuer, idp, migrator_engine, world, "agency_staff")
    url = f"/api/v1/applications/{world['application']}/reject"
    assert (await client.post(url, headers=staff, json={"reason": "   "})).status_code == 422
    r = await client.post(url, headers=staff, json={"reason": "References were poor"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected"
    assert r.json()["decision"]["reason"] == "References were poor"
    rej = (await audit_rows(migrator_engine, world["agency"], "application.reject"))[-1]
    assert rej["metadata"] == {"previous_status": "submitted"}
    applicant = await bearer_for_role(
        issuer, idp, migrator_engine, "applicant", world["agency"], world["lead"]
    )
    seen = (
        await client.get(
            f"/api/v1/applications/{world['application']}", headers=applicant["headers"]
        )
    ).json()
    assert seen["status"] == "rejected" and seen["decision"]["reason"] is None
    again = await client.post(url, headers=staff, json={"reason": "Twice"})
    assert again.status_code == 409


async def test_decisions_on_withdrawn_application_conflict_and_applicant_cannot_decide(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, authority="agency", checks="passed")
    applicant = await bearer_for_role(
        issuer, idp, migrator_engine, "applicant", world["agency"], world["lead"]
    )
    url = f"/api/v1/applications/{world['application']}"
    assert (await client.post(f"{url}/approve", headers=applicant["headers"])).status_code == 403
    assert (await client.post(f"{url}/withdraw", headers=applicant["headers"])).status_code == 200
    staff = await _caller(issuer, idp, migrator_engine, world, "agency_staff")
    assert (await client.post(f"{url}/approve", headers=staff)).status_code == 409
    r = await client.post(f"{url}/reject", headers=staff, json={"reason": "x"})
    assert r.status_code == 409


async def test_approve_on_archived_property_conflicts(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, checks="passed")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE properties SET archived_at = now() WHERE id = :p"),
            {"p": world["property"]},
        )
    h = await _caller(issuer, idp, migrator_engine, world, "landlord")
    r = await client.post(f"/api/v1/applications/{world['application']}/approve", headers=h)
    assert r.status_code == 409
    async with migrator_engine.connect() as conn:
        status = (
            await conn.execute(
                text("SELECT status FROM applications WHERE id = :a"), {"a": world["application"]}
            )
        ).scalar_one()
    assert status == "submitted"  # the whole approval rolled back


async def test_landlord_cannot_decide_own_application_on_another_landlords_property(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, checks="passed")
    agency = world["agency"]
    me = world["landlord"]  # landlord of the first property, applies to a second one
    other_landlord = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, other_landlord, "landlord")
    prop2 = await create_property(migrator_engine, agency, approval_authority="landlord")
    await create_landlord_link(migrator_engine, agency, prop2, other_landlord)
    listing2 = await create_listing(migrator_engine, agency, prop2, status="published")
    await create_membership(migrator_engine, agency, me, "applicant")
    mine = await create_application(migrator_engine, agency, listing2, me)
    caller = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency, me)
    h = caller["headers"]
    detail = await client.get(f"/api/v1/applications/{mine}", headers=h)
    assert detail.status_code == 200 and detail.json()["can_decide"] is False
    # The property resolver hides the other landlord's property from them, so the decision is
    # refused with 404 before the decide rule runs (the `is_landlord` check is a second line).
    for action, body in (("approve", None), ("reject", {"reason": "Not suitable"})):
        r = await client.post(f"/api/v1/applications/{mine}/{action}", headers=h, json=body)
        assert r.status_code == 404, r.text
    async with migrator_engine.connect() as conn:
        status = (
            await conn.execute(text("SELECT status FROM applications WHERE id = :a"), {"a": mine})
        ).scalar_one()
    assert status == "submitted"


async def test_approve_refused_when_lead_membership_removed(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, checks="passed")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE memberships SET status = 'removed' WHERE agency_id = :a AND user_id = :u"),
            {"a": world["agency"], "u": world["lead"]},
        )
    h = await _caller(issuer, idp, migrator_engine, world, "landlord")
    r = await client.post(f"/api/v1/applications/{world['application']}/approve", headers=h)
    assert r.status_code == 409
    assert r.json()["detail"] == "The lead applicant no longer has access"
    async with migrator_engine.connect() as conn:
        status = (
            await conn.execute(
                text("SELECT status FROM applications WHERE id = :a"), {"a": world["application"]}
            )
        ).scalar_one()
        tenancies = (
            await conn.execute(
                text("SELECT count(*) FROM tenancies WHERE application_id = :a"),
                {"a": world["application"]},
            )
        ).scalar_one()
    assert (status, tenancies) == ("submitted", 0)


async def test_reject_reason_length_bound(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, authority="agency")
    staff = await _caller(issuer, idp, migrator_engine, world, "agency_staff")
    url = f"/api/v1/applications/{world['application']}/reject"
    assert (await client.post(url, headers=staff, json={"reason": "x" * 2001})).status_code == 422
    assert (await client.post(url, headers=staff, json={"reason": "x" * 2000})).status_code == 200


async def test_landlord_rejects_and_sees_reason(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, authority="landlord")
    h = await _caller(issuer, idp, migrator_engine, world, "landlord")
    r = await client.post(
        f"/api/v1/applications/{world['application']}/reject",
        headers=h,
        json={"reason": "Prefer a longer tenancy"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected"
    assert r.json()["decision"]["reason"] == "Prefer a longer tenancy"


async def test_other_agency_staff_get_404_on_decisions(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    world = await _world(migrator_engine, authority="agency", checks="passed")
    outsider = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff")
    base = f"/api/v1/applications/{world['application']}"
    r = await client.post(f"{base}/approve", headers=outsider["headers"])
    assert r.status_code == 404
    r = await client.post(f"{base}/reject", headers=outsider["headers"], json={"reason": "x"})
    assert r.status_code == 404
