from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role, login_with_role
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
    create_tenancy,
    create_user,
    set_user_erased,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration


@pytest.fixture
async def staff(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
) -> dict[str, Any]:
    me = await login_with_role(client, cognito, idp, migrator_engine, "agency_staff")
    me["h"] = {"X-CSRF-Token": me["csrf"]}
    return me


async def _lead_person(engine: AsyncEngine, application: UUID) -> UUID:
    async with engine.connect() as conn:
        person: UUID = (
            await conn.execute(
                text(
                    "SELECT id FROM application_people WHERE application_id = :a AND kind = 'lead'"
                ),
                {"a": application},
            )
        ).scalar_one()
    return person


async def _application(
    engine: AsyncEngine,
    agency: UUID,
    *,
    jurisdiction: str = "england",
    approval_authority: str = "landlord",
    lead: UUID | None = None,
    status: str = "submitted",
) -> dict[str, UUID]:
    prop = await create_property(
        engine, agency, jurisdiction=jurisdiction, approval_authority=approval_authority
    )
    listing = await create_listing(engine, agency, prop, status="published")
    lead_user = lead or await create_user(engine, full_name="Amelia Grant")
    application = await create_application(
        engine, agency, listing, lead_user, status=status, lead_full_name="Amelia Grant"
    )
    person = await _lead_person(engine, application)
    for key in ("right_to_rent", "affordability"):
        await create_application_check(engine, agency, person, key)
    occupier = await add_application_person(
        engine, agency, application, kind="occupier", full_name="Ben Grant"
    )
    await create_application_check(engine, agency, occupier, "right_to_rent")
    return {
        "property": prop,
        "listing": listing,
        "application": application,
        "lead": lead_user,
        "person": person,
        "occupier": occupier,
    }


async def _status(engine: AsyncEngine, application: UUID) -> str:
    async with engine.connect() as conn:
        status: str = (
            await conn.execute(
                text("SELECT status FROM applications WHERE id = :a"), {"a": application}
            )
        ).scalar_one()
    return status


async def test_staff_detail_has_checks_and_required_flags(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    world = await _application(migrator_engine, staff["agency"])
    r = await client.get(f"/api/v1/applications/{world['application']}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["property_address"].endswith("London E14 5AB")
    assert (body["can_review"], body["can_decide"], body["can_withdraw"]) == (True, False, False)
    lead, occupier = body["people"]
    assert lead["kind"] == "lead" and lead["full_name"] == "Amelia Grant"
    assert [(c["check_type_key"], c["required"], c["status"]) for c in lead["checks"]] == [
        ("right_to_rent", True, "pending"),
        ("affordability", False, "pending"),
    ]
    assert [c["check_type_key"] for c in occupier["checks"]] == ["right_to_rent"]


async def test_right_to_rent_not_required_outside_england(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    world = await _application(migrator_engine, staff["agency"], jurisdiction="scotland")
    body = (await client.get(f"/api/v1/applications/{world['application']}")).json()
    assert all(not c["required"] for p in body["people"] for c in p["checks"])


async def test_can_decide_follows_approval_authority_for_staff(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    world = await _application(migrator_engine, staff["agency"], approval_authority="agency")
    body = (await client.get(f"/api/v1/applications/{world['application']}")).json()
    assert body["can_decide"] is True


async def test_record_check_moves_to_under_review_and_audits(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    world = await _application(migrator_engine, agency)
    url = (
        f"/api/v1/applications/{world['application']}/people/{world['person']}"
        "/checks/right_to_rent"
    )
    r = await client.put(
        url,
        headers=staff["h"],
        json={"status": "passed", "note": "  Passport seen  ", "follow_up_on": "2027-06-30"},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["status"], out["required"], out["note"], out["follow_up_on"]) == (
        "passed",
        True,
        "Passport seen",
        "2027-06-30",
    )
    assert out["checked_by_name"] == "Test User" and out["checked_at"]
    assert await _status(migrator_engine, world["application"]) == "under_review"
    check = (await audit_rows(migrator_engine, agency, "application.check"))[-1]
    assert check["metadata"] == {
        "person_id": str(world["person"]),
        "check_type": "right_to_rent",
        "status": "passed",
    }
    again = await client.put(url, headers=staff["h"], json={"status": "failed"})
    assert again.status_code == 200
    assert await _status(migrator_engine, world["application"]) == "under_review"


@pytest.mark.parametrize(
    ("case", "status"),
    [
        ("unknown_key", 404),
        ("not_applicable", 404),
        ("other_application_person", 404),
        ("pending_is_not_a_result", 422),
        ("decided_application", 409),
    ],
)
async def test_record_check_refusals(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    case: str,
    status: int,
) -> None:
    agency = staff["agency"]
    world = await _application(
        migrator_engine, agency, status="rejected" if case == "decided_application" else "submitted"
    )
    person, key, body = world["person"], "right_to_rent", {"status": "passed"}
    if case == "unknown_key":
        key = "astrology"
    elif case == "not_applicable":
        person, key = world["occupier"], "affordability"
    elif case == "other_application_person":
        person = (await _application(migrator_engine, agency))["person"]
    elif case == "pending_is_not_a_result":
        body = {"status": "pending"}
    r = await client.put(
        f"/api/v1/applications/{world['application']}/people/{person}/checks/{key}",
        headers=staff["h"],
        json=body,
    )
    assert r.status_code == status, r.text


async def test_withdraw_by_lead_applicant_only(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    applicant = await bearer_for_role(issuer, idp, migrator_engine, "applicant")
    agency = applicant["agency"]
    world = await _application(migrator_engine, agency, lead=applicant["user"])
    other = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency)
    url = f"/api/v1/applications/{world['application']}/withdraw"
    assert (await client.post(url, headers=other["headers"])).status_code == 404
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", agency)
    assert (await client.post(url, headers=staff["headers"])).status_code == 403
    r = await client.post(url, headers=applicant["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "withdrawn" and r.json()["can_withdraw"] is False
    assert r.json()["tenancy_id"] is None
    w = (await audit_rows(migrator_engine, agency, "application.withdraw"))[-1]
    assert w["metadata"] == {"previous_status": "submitted"}
    assert (await client.post(url, headers=applicant["headers"])).status_code == 409
    async with migrator_engine.connect() as conn:
        withdrawn_at = (
            await conn.execute(
                text("SELECT withdrawn_at FROM applications WHERE id = :a"),
                {"a": world["application"]},
            )
        ).scalar_one()
    assert withdrawn_at is not None


async def test_resolver_applicants_and_landlords_see_only_their_own(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    agency = await create_agency(migrator_engine)
    applicant_a = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency)
    applicant_b = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency)
    a = await _application(migrator_engine, agency, lead=applicant_a["user"])
    b = await _application(migrator_engine, agency, lead=applicant_b["user"])
    ha = applicant_a["headers"]
    assert (
        await client.get(f"/api/v1/applications/{a['application']}", headers=ha)
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/applications/{b['application']}", headers=ha)
    ).status_code == 404
    listed = (await client.get("/api/v1/applications", headers=ha)).json()["items"]
    assert [i["id"] for i in listed] == [str(a["application"])]
    assert listed[0]["property_address"] == "Canary Wharf"

    landlord_user = await create_user(migrator_engine, full_name="Lorna Landlord")
    await create_membership(migrator_engine, agency, landlord_user, "landlord")
    await create_landlord_link(migrator_engine, agency, a["property"], landlord_user)
    landlord = await bearer_for_role(
        issuer, idp, migrator_engine, "landlord", agency, landlord_user
    )
    hl = landlord["headers"]
    detail = await client.get(f"/api/v1/applications/{a['application']}", headers=hl)
    assert detail.status_code == 200
    body = detail.json()
    assert body["can_decide"] is True and body["can_review"] is False  # authority = landlord
    assert body["people"][0]["checks"]  # landlords see checks; applicants do not
    assert (
        await client.get(f"/api/v1/applications/{b['application']}", headers=hl)
    ).status_code == 404
    assert [
        i["id"] for i in (await client.get("/api/v1/applications", headers=hl)).json()["items"]
    ] == [str(a["application"])]
    tenant = await bearer_for_role(issuer, idp, migrator_engine, "tenant", agency)
    assert (await client.get("/api/v1/applications", headers=tenant["headers"])).status_code == 403
    denied = await audit_rows(migrator_engine, agency, "permission.applications.view")
    assert denied[-1]["outcome"] == "denied"


async def test_list_filters_paging_and_erased_lead(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    first = await _application(migrator_engine, agency)
    prop, listing = first["property"], first["listing"]
    more = [
        await create_application(
            migrator_engine, agency, listing, await create_user(migrator_engine)
        )
        for _ in range(2)
    ]
    rejected = await create_application(
        migrator_engine, agency, listing, await create_user(migrator_engine), status="rejected"
    )
    await set_user_erased(migrator_engine, first["lead"])
    page = (await client.get(f"/api/v1/applications?property_id={prop}&limit=2")).json()
    rest = (
        await client.get(
            f"/api/v1/applications?property_id={prop}&limit=2&cursor={page['next_cursor']}"
        )
    ).json()
    ids = {i["id"] for i in page["items"] + rest["items"]}
    assert ids == {str(first["application"]), str(rejected), *map(str, more)}
    names = {i["id"]: i["lead_name"] for i in page["items"] + rest["items"]}
    assert names[str(first["application"])] == "Erased person"
    only = (await client.get(f"/api/v1/applications?property_id={prop}&status=rejected")).json()
    assert [i["id"] for i in only["items"]] == [str(rejected)]
    detail = (await client.get(f"/api/v1/applications/{first['application']}")).json()
    assert (detail["people"][0]["full_name"], detail["people"][0]["email"]) == (
        "Erased person",
        None,
    )
    rej = (await client.get(f"/api/v1/applications/{rejected}")).json()
    assert rej["decision"]["reason"] == "Did not meet criteria"


async def test_applicant_sees_no_internal_decision_reason(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    applicant = await bearer_for_role(issuer, idp, migrator_engine, "applicant")
    agency = applicant["agency"]
    world = await _application(migrator_engine, agency, lead=applicant["user"], status="rejected")
    body = (
        await client.get(
            f"/api/v1/applications/{world['application']}", headers=applicant["headers"]
        )
    ).json()
    assert body["status"] == "rejected"
    assert body["decision"]["reason"] is None and body["decision"]["decided_by_name"] is None
    assert body["decision"]["decided_at"]


async def test_other_agency_application_is_not_found_and_unchanged(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    other = await create_agency(migrator_engine)
    world = await _application(migrator_engine, other)
    app_id, h = world["application"], staff["h"]
    responses = [
        await client.get(f"/api/v1/applications/{app_id}"),
        await client.put(
            f"/api/v1/applications/{app_id}/people/{world['person']}/checks/right_to_rent",
            headers=h,
            json={"status": "passed"},
        ),
        await client.get(f"/api/v1/applications/{uuid4()}"),
    ]
    assert [r.status_code for r in responses] == [404, 404, 404]
    assert (await client.get(f"/api/v1/applications?property_id={world['property']}")).json()[
        "items"
    ] == []
    assert await _status(migrator_engine, app_id) == "submitted"


async def test_move_in_date_is_returned_as_iso_date(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    world = await _application(migrator_engine, staff["agency"])
    body = (await client.get(f"/api/v1/applications/{world['application']}")).json()
    assert date.fromisoformat(body["move_in_date"]) > date.today()


async def test_linked_joint_applicant_sees_but_cannot_withdraw_and_strangers_see_nothing(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    lead = await bearer_for_role(issuer, idp, migrator_engine, "applicant")
    agency = lead["agency"]
    world = await _application(migrator_engine, agency, lead=lead["user"])
    joint = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency)
    stranger = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency)
    await add_application_person(
        migrator_engine,
        agency,
        world["application"],
        kind="joint_applicant",
        user_id=joint["user"],
    )
    url = f"/api/v1/applications/{world['application']}"
    seen = await client.get(url, headers=joint["headers"])
    assert seen.status_code == 200 and seen.json()["can_withdraw"] is False
    assert seen.json()["tenancy_id"] is None
    assert [
        i["id"]
        for i in (await client.get("/api/v1/applications", headers=joint["headers"])).json()[
            "items"
        ]
    ] == [str(world["application"])]
    assert (await client.get(url, headers=stranger["headers"])).status_code == 404
    assert (await client.post(url + "/withdraw", headers=joint["headers"])).status_code == 404
    assert (await client.post(url + "/withdraw", headers=stranger["headers"])).status_code == 404
    assert await _status(migrator_engine, world["application"]) == "submitted"


async def test_tenancy_id_is_hidden_from_applicants_but_shown_to_staff(
    client: AsyncClient,
    idp: FakeIdentityProvider,
    issuer: FakeIssuer,
    migrator_engine: AsyncEngine,
) -> None:
    applicant = await bearer_for_role(issuer, idp, migrator_engine, "applicant")
    agency = applicant["agency"]
    world = await _application(migrator_engine, agency, lead=applicant["user"], status="approved")
    tenancy = await create_tenancy(
        migrator_engine, agency, world["property"], application_id=world["application"]
    )
    url = f"/api/v1/applications/{world['application']}"
    assert (await client.get(url, headers=applicant["headers"])).json()["tenancy_id"] is None
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", agency)
    assert (await client.get(url, headers=staff["headers"])).json()["tenancy_id"] == str(tenancy)


async def test_landlord_who_is_lead_gets_reduced_view_of_own_application(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    """Final review I2: the reduced view follows the caller's link to the record, not the
    active membership. A landlord applying for someone else's property is an applicant there."""
    agency = await create_agency(migrator_engine)
    landlord = await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency)
    await create_membership(migrator_engine, agency, landlord["user"], "applicant")
    own = await create_property(migrator_engine, agency)
    await create_landlord_link(migrator_engine, agency, own, landlord["user"])
    world = await _application(migrator_engine, agency, lead=landlord["user"], status="rejected")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE applications SET decision_reason = 'INTERNAL: poor reference' "
                "WHERE id = :a"
            ),
            {"a": world["application"]},
        )
    # An application for the landlord's own property keeps the full view.
    own_listing = await create_listing(migrator_engine, agency, own, status="published")
    tenant = await create_user(migrator_engine, full_name="Other Lead")
    theirs = await create_application(migrator_engine, agency, own_listing, tenant)

    r = await client.get(
        f"/api/v1/applications/{world['application']}", headers=landlord["headers"]
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["decision"]["reason"] is None and body["decision"]["decided_by_name"] is None
    assert all(p["checks"] == [] for p in body["people"])
    assert body["tenancy_id"] is None
    assert not body["property_address"].endswith("E14 5AB")

    full = (await client.get(f"/api/v1/applications/{theirs}", headers=landlord["headers"])).json()
    assert full["property_address"].endswith("London E14 5AB")

    page = (await client.get("/api/v1/applications", headers=landlord["headers"])).json()
    by_id = {i["id"]: i["property_address"] for i in page["items"]}
    assert not by_id[str(world["application"])].endswith("E14 5AB")
    assert by_id[str(theirs)].endswith("London E14 5AB")
