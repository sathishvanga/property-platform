import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.auth_helpers import bearer_for_role
from tests.factories import (
    add_application_person,
    add_tenancy_tenant,
    audit_rows,
    complete_agreement,
    create_agency,
    create_application,
    create_landlord_link,
    create_listing,
    create_membership,
    create_property,
    create_tenancy,
    create_user,
    create_viewing,
    make_operator,
    sync_listing,
)
from tests.fakes import FakeIdentityProvider
from tests.oidc_fakes import FakeIssuer

pytestmark = pytest.mark.integration


async def _statuses(
    engine: AsyncEngine, agency: UUID, ids: list[UUID]
) -> dict[UUID, tuple[Any, ...]]:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        rows = await conn.execute(
            text(
                "SELECT id, status, cancel_reason, cancelled_by FROM viewings WHERE id = ANY(:ids)"
            ),
            {"ids": ids},
        )
        return {r[0]: (r[1], r[2], r[3]) for r in rows}


async def _world(engine: AsyncEngine, **property_kw: Any) -> dict[str, Any]:
    """A published listing with one viewing in each state."""
    agency = await create_agency(engine)
    prop = await create_property(engine, agency, **property_kw)
    listing = await create_listing(engine, agency, prop, status="published")
    viewings = {}
    for status in ("requested", "scheduled", "attended", "cancelled"):
        viewings[status] = await create_viewing(
            engine, agency, listing, await create_user(engine), status=status
        )
    return {"agency": agency, "property": prop, "listing": listing, "viewings": viewings}


async def _cancel_audits(engine: AsyncEngine, agency: UUID) -> list[tuple[str, Any, UUID]]:
    return [
        (a["target_id"], a["metadata"], a["actor_user_id"])
        for a in await audit_rows(engine, agency, "viewing.cancel")
    ]


async def test_closing_a_listing_cancels_its_open_viewings(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    world = await _world(migrator_engine)
    v = world["viewings"]
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", world["agency"])
    r = await client.post(f"/api/v1/listings/{world['listing']}/close", headers=staff["headers"])
    assert r.status_code == 200, r.text
    rows = await _statuses(migrator_engine, world["agency"], list(v.values()))
    closed = ("cancelled", "listing_closed", staff["user"])
    assert rows[v["requested"]] == closed and rows[v["scheduled"]] == closed
    assert rows[v["attended"]][0] == "attended"
    assert rows[v["cancelled"]][1] == "other"  # an earlier cancellation is untouched
    assert sorted(await _cancel_audits(migrator_engine, world["agency"])) == sorted(
        (str(v[s]), {"reason": "listing_closed"}, staff["user"]) for s in ("requested", "scheduled")
    )


async def test_activating_a_tenancy_cancels_the_viewings_of_the_listing_it_closes(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    world = await _world(migrator_engine)
    agency, v = world["agency"], world["viewings"]
    tenant = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, tenant, "applicant")
    tenancy = await create_tenancy(
        migrator_engine, agency, world["property"], start_date=date.today() + timedelta(days=20)
    )
    await add_tenancy_tenant(migrator_engine, agency, tenancy, user_id=tenant, is_lead=True)
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", agency)
    await complete_agreement(migrator_engine, agency, tenancy)
    r = await client.post(f"/api/v1/tenancies/{tenancy}/activate", headers=staff["headers"])
    assert r.status_code == 200, r.text
    rows = await _statuses(migrator_engine, agency, [v["requested"], v["scheduled"]])
    assert set(rows.values()) == {("cancelled", "listing_closed", staff["user"])}


async def test_approving_an_application_cancels_other_open_viewings_but_keeps_its_applicants(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    # Outside England no check is required, so the landlord can approve at once.
    world = await _world(migrator_engine, jurisdiction="wales", approval_authority="landlord")
    agency, v = world["agency"], world["viewings"]
    landlord = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, landlord, "landlord")
    await create_landlord_link(migrator_engine, agency, world["property"], landlord)
    lead = await create_user(migrator_engine, full_name="Amelia Grant")
    await create_membership(migrator_engine, agency, lead, "applicant")
    leads_viewing = await create_viewing(
        migrator_engine, agency, world["listing"], lead, status="scheduled"
    )
    application = await create_application(migrator_engine, agency, world["listing"], lead)
    joint = await create_user(migrator_engine, full_name="Sam Grant")
    await create_membership(migrator_engine, agency, joint, "applicant")
    await add_application_person(
        migrator_engine, agency, application, kind="joint_applicant", user_id=joint
    )
    joints_viewing = await create_viewing(migrator_engine, agency, world["listing"], joint)
    occupier = await create_user(migrator_engine)
    await add_application_person(
        migrator_engine, agency, application, kind="occupier", user_id=occupier
    )
    occupiers_viewing = await create_viewing(migrator_engine, agency, world["listing"], occupier)
    h = (await bearer_for_role(issuer, idp, migrator_engine, "landlord", agency, landlord))[
        "headers"
    ]
    r = await client.post(f"/api/v1/applications/{application}/approve", headers=h)
    assert r.status_code == 200, r.text
    rows = await _statuses(
        migrator_engine,
        agency,
        [leads_viewing, joints_viewing, occupiers_viewing, v["requested"], v["scheduled"]],
    )
    assert rows[leads_viewing][0] == "scheduled"
    assert rows[joints_viewing][0] == "requested"  # a joint applicant keeps theirs too
    gone = ("cancelled", "no_longer_available", landlord)
    assert rows[v["requested"]] == rows[v["scheduled"]] == rows[occupiers_viewing] == gone
    reasons = {m["reason"] for _, m, _ in await _cancel_audits(migrator_engine, agency)}
    assert reasons == {"no_longer_available"}


async def test_an_operator_take_down_leaves_viewings_alone(
    client: AsyncClient, issuer: FakeIssuer, migrator_engine: AsyncEngine
) -> None:
    world = await _world(migrator_engine)
    v = world["viewings"]
    await sync_listing(migrator_engine, world["agency"], world["listing"])
    sub = f"sub-{uuid.uuid4()}"
    operator = await create_user(migrator_engine, sub=sub)
    await make_operator(migrator_engine, operator)
    async with migrator_engine.connect() as conn:
        slug = (
            await conn.execute(
                text("SELECT slug FROM listings WHERE id = :l"), {"l": world["listing"]}
            )
        ).scalar_one()
    r = await client.post(
        f"/api/v1/operator/listings/{slug}/take-down",
        headers={"Authorization": f"Bearer {issuer.access_token(sub)}"},
        json={"reason": "scam", "note": "Fake"},
    )
    assert r.status_code == 200, r.text
    rows = await _statuses(migrator_engine, world["agency"], [v["requested"], v["scheduled"]])
    assert sorted(s for s, _, _ in rows.values()) == ["requested", "scheduled"]
    assert await _cancel_audits(migrator_engine, world["agency"]) == []


async def test_stopping_applications_by_hand_refuses_new_requests_but_keeps_open_viewings(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    world = await _world(migrator_engine)
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", world["agency"])
    r = await client.patch(
        f"/api/v1/listings/{world['listing']}",
        headers=staff["headers"],
        json={"accepting_applications": False},
    )
    assert r.status_code == 200, r.text
    rows = await _statuses(migrator_engine, world["agency"], [world["viewings"]["requested"]])
    assert [s for s, _, _ in rows.values()] == ["requested"]


async def test_the_application_shows_the_leads_latest_viewing_that_was_not_cancelled(
    client: AsyncClient, issuer: FakeIssuer, idp: FakeIdentityProvider, migrator_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    listing = await create_listing(migrator_engine, agency, prop, status="published")
    other_listing_prop = await create_property(migrator_engine, agency)
    other_listing = await create_listing(
        migrator_engine, agency, other_listing_prop, status="published"
    )
    lead = await bearer_for_role(issuer, idp, migrator_engine, "applicant", agency)
    application = await create_application(migrator_engine, agency, listing, lead["user"])
    staff = (await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", agency))["headers"]
    url = f"/api/v1/applications/{application}"

    async def shown(headers: dict[str, str]) -> Any:
        return (await client.get(url, headers=headers)).json()["viewing"]

    assert await shown(staff) is None
    await create_viewing(migrator_engine, agency, other_listing, lead["user"])  # another listing
    await create_viewing(migrator_engine, agency, listing, lead["user"], status="cancelled")
    assert await shown(staff) is None  # cancelled viewings are ignored

    attended_at = datetime(2027, 1, 14, 10, 30, tzinfo=UTC)
    await create_viewing(
        migrator_engine,
        agency,
        listing,
        lead["user"],
        status="attended",
        starts_at=attended_at,
        staff_note="Keen, asked about parking",
    )
    full = await shown(staff)
    assert datetime.fromisoformat(full["starts_at"]) == attended_at
    assert (full["status"], full["note"]) == ("attended", "Keen, asked about parking")
    own = await shown(lead["headers"])
    assert (own["status"], own["note"]) == ("attended", None)  # applicants never see the note

    await create_viewing(migrator_engine, agency, listing, lead["user"])  # asked again since
    latest = await shown(staff)
    assert (latest["status"], latest["starts_at"], latest["note"]) == ("requested", None, None)
