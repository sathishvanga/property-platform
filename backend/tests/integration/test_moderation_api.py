"""Operator actions (spec 7.3, 7.4, 7.5): queue, lookup, take down, restore, dismiss."""

import asyncio
import uuid
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.marketplace.schemas import OperatorListingOut
from tests.auth_helpers import bearer_for_role, login_as, me
from tests.factories import (
    create_agency,
    create_application,
    create_listing,
    create_listing_photo,
    create_membership,
    create_property,
    create_user,
    make_operator,
    marketplace_row,
    random_slug,
    sync_listing,
)
from tests.fakes import FakeIdentityProvider, FakeMediaStore
from tests.image_factory import image_bytes
from tests.oidc_fakes import FakeCognito, FakeIssuer

pytestmark = pytest.mark.integration
OP = "/api/v1/operator"
PUBLIC = "/api/v1/public/marketplace"
APPLY_BODY = {
    "move_in_date": (date.today() + timedelta(days=30)).isoformat(),
    "lead": {"full_name": "Amelia Grant", "employment_status": "employed"},
}
OPERATOR_FIELDS = {
    "slug",
    "headline",
    "description",
    "area_label",
    "town",
    "postcode_district",
    "property_type",
    "bedrooms",
    "bathrooms",
    "furnishing",
    "rent_pence",
    "rent_frequency",
    "rent_pcm_pence",
    "deposit_pence",
    "available_from",
    "accepting_applications",
    "published_at",
    "advertiser_label",
    "photos",
    "apply_path",
    "hidden_at",
    "hidden_reason",
    "not_public",
}


def test_operators_see_public_listing_fields_only() -> None:
    assert set(OperatorListingOut.model_fields) == OPERATOR_FIELDS


async def _live(engine: AsyncEngine, headline: str | None = None) -> dict[str, Any]:
    agency = await create_agency(engine)
    slug = random_slug()
    listing = await create_listing(
        engine,
        agency,
        await create_property(engine, agency),
        status="published",
        slug=slug,
        headline=headline or f"Flat {uuid.uuid4().hex[:8]}",
    )
    await create_listing_photo(engine, agency, listing)
    await sync_listing(engine, agency, listing)
    return {"agency": agency, "listing": listing, "slug": slug}


async def _report(client: AsyncClient, slug: str, reason: str, ip: str) -> None:
    r = await client.post(
        f"{PUBLIC}/reports",
        json={"slug": slug, "reason": reason, "note": f"note from {ip}"},
        headers={"X-Forwarded-For": ip},
    )
    assert r.status_code == 202, r.text


@pytest.fixture
async def operator(
    client: AsyncClient, cognito: FakeCognito, migrator_engine: AsyncEngine
) -> dict[str, Any]:
    sub, email = f"sub-{uuid.uuid4()}", f"ops-{uuid.uuid4().hex[:8]}@example.com"
    user = await create_user(migrator_engine, sub=sub, email=email)
    await make_operator(migrator_engine, user)
    await login_as(client, cognito, sub=sub, email=email)
    return {"user": user, "h": {"X-CSRF-Token": (await me(client))["csrf_token"]}}


async def _audit(engine: AsyncEngine, listing: UUID) -> list[tuple[str, Any, UUID]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT action, metadata, actor_user_id FROM audit_log WHERE agency_id IS NULL "
                "AND target_type = 'listing' AND target_id = :t ORDER BY id"
            ),
            {"t": str(listing)},
        )
        return [(r[0], r[1], r[2]) for r in rows]


async def test_reports_queue_groups_open_reports_by_listing(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    older, newer = await _live(migrator_engine), await _live(migrator_engine)
    # Reports arrive through the public route (the test client has no proxy hops, so
    # "X-Forwarded-For" is ignored and every report comes from the same address).
    await _report(client, older["slug"], "scam", "a")
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO listing_reports (listing_id, listing_slug, reason, created_at) "
                "VALUES (:l, :s, 'scam', now() - interval '2 hours'), "
                "(:l, :s, 'misleading', now() - interval '1 hour')"
            ),
            {"l": older["listing"], "s": older["slug"]},
        )
    await _report(client, newer["slug"], "offensive", "b")
    r = await client.get(f"{OP}/reports")
    assert r.status_code == 200, r.text
    groups = {g["slug"]: g for g in r.json()["items"]}
    assert groups[older["slug"]]["reasons"] == {"misleading": 1, "scam": 2}
    assert groups[older["slug"]]["open_reports"] == 3
    assert groups[older["slug"]]["on_marketplace"] is True
    assert groups[older["slug"]]["hidden"] is False
    assert groups[newer["slug"]]["reasons"] == {"offensive": 1}
    order = [g["slug"] for g in r.json()["items"]]
    assert order.index(newer["slug"]) < order.index(older["slug"])  # newest report first


async def test_report_detail_shows_the_listing_and_every_open_report(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    live = await _live(migrator_engine)
    await _report(client, live["slug"], "scam", "c")
    r = await client.get(f"{OP}/listings/{live['slug']}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["listing"]) == OPERATOR_FIELDS
    assert body["moderation"] is None
    (report,) = body["open_reports"]
    assert (report["reason"], report["note"], report["contact_email"]) == (
        "scam",
        "note from c",
        None,
    )
    assert (await client.get(f"{OP}/listings/{random_slug()}")).status_code == 404


async def test_take_down_hides_everywhere_and_refuses_new_applications(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    operator: dict[str, Any],
) -> None:
    live = await _live(migrator_engine)
    slug, listing, agency = live["slug"], live["listing"], live["agency"]
    applicant = await create_user(migrator_engine)
    await create_membership(migrator_engine, agency, applicant, "applicant")
    application = await create_application(migrator_engine, agency, listing, applicant)
    await _report(client, slug, "scam", "d")
    h = operator["h"]

    r = await client.post(
        f"{OP}/listings/{slug}/take-down", headers=h, json={"reason": "scam", "note": "Fake"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["listing"]["hidden_reason"] == "scam" and r.json()["open_reports"] == []
    assert r.json()["moderation"]["note"] == "Fake"
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["hidden_reason"] == "scam" and row["hidden_at"] is not None
    # Out of search at once, the public page 410, the apply link and old payload refused.
    assert (await client.get(f"{PUBLIC}/listings/{slug}")).status_code == 410
    found = (await client.get(f"{PUBLIC}/search", params={"location": "London"})).json()
    assert slug not in {i["slug"] for i in found["items"]}
    assert (await client.get(f"/api/v1/public/listings/{slug}")).status_code == 404
    someone = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin")
    client.cookies.clear()
    bearer = {"Authorization": someone["headers"]["Authorization"]}
    applied = await client.post(f"/api/v1/apply/{slug}", json=APPLY_BODY, headers=bearer)
    assert applied.status_code == 404  # the same answer as a closed listing
    async with migrator_engine.connect() as conn:
        status = (
            await conn.execute(
                text(
                    "SELECT a.status, r.resolution FROM applications a, listing_reports r "
                    "WHERE a.id = :a AND r.listing_id = :l"
                ),
                {"a": application, "l": listing},
            )
        ).one()
    assert tuple(status) == ("submitted", "taken_down")  # existing application untouched
    assert await _audit(migrator_engine, listing) == [
        ("marketplace.take_down", {"reason": "scam"}, operator["user"])
    ]


async def test_take_down_restore_and_dismiss_refusals(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    live = await _live(migrator_engine)
    slug, h = live["slug"], operator["h"]
    body = {"reason": "misleading", "note": "Wrong rent"}

    async def post(path: str, json: Any = None) -> tuple[int, str | None]:
        r = await client.post(f"{OP}/listings/{path}", headers=h, json=json)
        return r.status_code, r.json().get("detail")

    assert await post(f"{random_slug()}/take-down", body) == (
        404,
        "This listing is not on the marketplace",
    )
    assert await post(f"{slug}/restore", {"note": "x"}) == (409, "This listing is not taken down")
    assert await post(f"{slug}/dismiss") == (409, "There are no open reports for this listing")
    assert (await post(f"{slug}/take-down", body))[0] == 200
    assert await post(f"{slug}/take-down", body) == (409, "This listing is already taken down")
    for bad in (
        {"reason": "misleading"},
        {"reason": "nope", "note": "x"},
        {"reason": "scam", "note": ""},
    ):
        assert (await post(f"{slug}/take-down", bad))[0] == 422
    assert (await post(f"{slug}/restore", {}))[0] == 422


async def test_restore_returns_a_published_listing_to_search(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    live = await _live(migrator_engine)
    slug, listing, h = live["slug"], live["listing"], operator["h"]
    await client.post(
        f"{OP}/listings/{slug}/take-down", headers=h, json={"reason": "other", "note": "Check"}
    )
    r = await client.post(f"{OP}/listings/{slug}/restore", headers=h, json={"note": "Checked"})
    assert r.status_code == 200, r.text
    assert r.json()["moderation"] is None and r.json()["listing"]["hidden_at"] is None
    assert (await client.get(f"{PUBLIC}/listings/{slug}")).status_code == 200
    assert (await client.get(f"/api/v1/public/listings/{slug}")).status_code == 200
    async with migrator_engine.connect() as conn:
        kept = (
            await conn.execute(
                text(
                    "SELECT note, restore_note, restored_by FROM listing_moderation "
                    "WHERE listing_id = :l"
                ),
                {"l": listing},
            )
        ).one()
    assert tuple(kept) == ("Check", "Checked", operator["user"])  # kept for review
    assert [a for a, _, _ in await _audit(migrator_engine, listing)] == [
        "marketplace.take_down",
        "marketplace.restore",
    ]
    restored = (await _audit(migrator_engine, listing))[-1]
    assert restored[1] in (None, {})  # notes are never audited


async def test_dismiss_resolves_reports_and_leaves_the_listing(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    live = await _live(migrator_engine)
    await _report(client, live["slug"], "already_let", "e")
    r = await client.post(f"{OP}/listings/{live['slug']}/dismiss", headers=operator["h"])
    assert r.status_code == 200, r.text
    assert r.json()["open_reports"] == [] and r.json()["listing"]["hidden_at"] is None
    async with migrator_engine.connect() as conn:
        resolution = (
            await conn.execute(
                text("SELECT resolution FROM listing_reports WHERE listing_id = :l"),
                {"l": live["listing"]},
            )
        ).scalar_one()
    assert resolution == "dismissed"
    audited = await _audit(migrator_engine, live["listing"])
    assert [a for a, _, _ in audited] == ["marketplace.dismiss"]
    queue = (await client.get(f"{OP}/reports")).json()["items"]
    assert live["slug"] not in {g["slug"] for g in queue}


async def test_lookup_finds_published_and_hidden_listings(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    marker = uuid.uuid4().hex[:10]
    shown = await _live(migrator_engine, headline=f"Sunny flat {marker}")
    hidden = await _live(migrator_engine, headline=f"Dark flat {marker}")
    await client.post(
        f"{OP}/listings/{hidden['slug']}/take-down",
        headers=operator["h"],
        json={"reason": "offensive", "note": "Photos"},
    )
    r = await client.get(f"{OP}/listings", params={"q": marker})
    assert r.status_code == 200, r.text
    assert {(i["slug"], i["hidden_reason"]) for i in r.json()} == {
        (shown["slug"], None),
        (hidden["slug"], "offensive"),
    }
    by_slug = (await client.get(f"{OP}/listings", params={"q": shown["slug"]})).json()
    assert [i["slug"] for i in by_slug] == [shown["slug"]]
    assert (await client.get(f"{OP}/listings", params={"q": "x"})).status_code == 422


async def test_the_agency_sees_the_take_down_and_editing_does_not_clear_it(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    operator: dict[str, Any],
) -> None:
    live = await _live(migrator_engine)
    await client.post(
        f"{OP}/listings/{live['slug']}/take-down",
        headers=operator["h"],
        json={"reason": "discriminatory", "note": "Wording"},
    )
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_staff", live["agency"])
    client.cookies.clear()
    h = staff["headers"]
    r = await client.get(f"/api/v1/listings/{live['listing']}", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["moderation"]["reason"] == "discriminatory"
    assert set(r.json()["moderation"]) == {"reason", "hidden_at"}  # never the operator's note
    r = await client.patch(
        f"/api/v1/listings/{live['listing']}", headers=h, json={"headline": "Reworded"}
    )
    assert r.status_code == 200 and r.json()["moderation"]["reason"] == "discriminatory"
    row = await marketplace_row(migrator_engine, live["listing"])
    assert row is not None and row["headline"] == "Reworded"
    assert row["hidden_reason"] == "discriminatory"
    listed = await client.get("/api/v1/listings", headers=h)
    assert [i["moderation"]["reason"] for i in listed.json()["items"]] == ["discriminatory"]


async def _close(engine: AsyncEngine, live: dict[str, Any]) -> None:
    """The agency closes the listing: its copy row goes (sync deletes unpublished listings)."""
    async with engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(live["agency"])}
        )
        await conn.execute(
            text("UPDATE listings SET status = 'closed', closed_at = now() WHERE id = :l"),
            {"l": live["listing"]},
        )
    await sync_listing(engine, live["agency"], live["listing"])
    assert await marketplace_row(engine, live["listing"]) is None


async def test_dismiss_reports_on_a_listing_its_agency_has_closed(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    live = await _live(migrator_engine)
    await _report(client, live["slug"], "scam", "f")
    await _close(migrator_engine, live)
    queue = (await client.get(f"{OP}/reports")).json()["items"]
    assert [g["on_marketplace"] for g in queue if g["slug"] == live["slug"]] == [False]
    r = await client.post(f"{OP}/listings/{live['slug']}/dismiss", headers=operator["h"])
    assert r.status_code == 200, r.text
    assert r.json()["listing"] is None and r.json()["open_reports"] == []
    async with migrator_engine.connect() as conn:
        resolution = (
            await conn.execute(
                text("SELECT resolution FROM listing_reports WHERE listing_id = :l"),
                {"l": live["listing"]},
            )
        ).scalar_one()
    assert resolution == "dismissed"
    queue = (await client.get(f"{OP}/reports")).json()["items"]
    assert live["slug"] not in {g["slug"] for g in queue}


async def test_restore_a_taken_down_listing_that_was_then_closed(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    live = await _live(migrator_engine)
    slug, h = live["slug"], operator["h"]
    await client.post(
        f"{OP}/listings/{slug}/take-down", headers=h, json={"reason": "scam", "note": "Fake"}
    )
    await _close(migrator_engine, live)
    r = await client.post(f"{OP}/listings/{slug}/restore", headers=h, json={"note": "Closed now"})
    assert r.status_code == 200, r.text
    assert r.json()["listing"] is None and r.json()["moderation"] is None
    async with migrator_engine.connect() as conn:
        kept = (
            await conn.execute(
                text(
                    "SELECT note, restore_note, restored_at IS NOT NULL FROM listing_moderation "
                    "WHERE listing_id = :l"
                ),
                {"l": live["listing"]},
            )
        ).one()
    assert tuple(kept) == ("Fake", "Closed now", True)
    assert await marketplace_row(migrator_engine, live["listing"]) is None
    assert (await client.get(f"{PUBLIC}/listings/{slug}")).status_code == 410


async def _photo_objects(media: FakeMediaStore, live: dict[str, Any], engine: AsyncEngine) -> str:
    """Stored objects for the live listing's one photo, private and published; returns its id."""
    async with engine.connect() as conn:
        photo = str(
            (
                await conn.execute(
                    text("SELECT id FROM listing_photos WHERE listing_id = :l"),
                    {"l": live["listing"]},
                )
            ).scalar_one()
        )
    for size in ("large", "thumb"):
        tail = f"{photo}/{size}.webp"
        await media.put(f"private/{live['agency']}/{live['listing']}/{tail}", b"x", "image/webp")
        await media.put(f"public/{live['slug']}/{tail}", b"x", "image/webp")
    return photo


async def test_take_down_unpublishes_the_photos_and_restore_publishes_them_again(
    client: AsyncClient,
    migrator_engine: AsyncEngine,
    operator: dict[str, Any],
    media: FakeMediaStore,
) -> None:
    live = await _live(migrator_engine)
    photo = await _photo_objects(media, live, migrator_engine)
    slug, h = live["slug"], operator["h"]
    public = {f"public/{slug}/{photo}/{size}.webp" for size in ("large", "thumb")}
    private = media.keys("private/")

    r = await client.post(
        f"{OP}/listings/{slug}/take-down", headers=h, json={"reason": "offensive", "note": "Photo"}
    )
    assert r.status_code == 200, r.text
    assert media.keys(f"public/{slug}/") == set()
    assert media.keys("private/") >= private  # nothing is lost
    # The operator still sees what they are judging, through short-lived signed URLs.
    (shown,) = r.json()["listing"]["photos"]
    assert shown["thumb_url"].startswith(f"https://media.test/get/private/{live['agency']}/")
    detail = (await client.get(f"{OP}/listings/{slug}")).json()
    assert detail["listing"]["photos"][0]["large_url"].startswith("https://media.test/get/private/")

    r = await client.post(f"{OP}/listings/{slug}/restore", headers=h, json={"note": "Fine"})
    assert r.status_code == 200, r.text
    assert media.keys(f"public/{slug}/") == public
    assert {media.cache_controls[k] for k in public} == {"public, max-age=3600"}
    assert r.json()["listing"]["photos"][0]["thumb_url"].startswith(
        f"https://media.test/media/{slug}/"
    )


async def test_restore_goes_ahead_when_a_photo_is_missing_from_storage(
    client: AsyncClient,
    migrator_engine: AsyncEngine,
    operator: dict[str, Any],
    media: FakeMediaStore,
) -> None:
    live = await _live(migrator_engine)  # a photo row with no stored object
    slug, h = live["slug"], operator["h"]
    body = {"reason": "other", "note": "Check"}
    assert (await client.post(f"{OP}/listings/{slug}/take-down", headers=h, json=body)).is_success
    r = await client.post(f"{OP}/listings/{slug}/restore", headers=h, json={"note": "Checked"})
    assert r.status_code == 200, r.text
    assert media.keys("public/") == set()


async def test_a_photo_added_to_a_taken_down_listing_is_not_published(
    client: AsyncClient,
    issuer: FakeIssuer,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    operator: dict[str, Any],
    media: FakeMediaStore,
) -> None:
    live = await _live(migrator_engine)
    slug, h, listing = live["slug"], operator["h"], live["listing"]
    body = {"reason": "scam", "note": "Check"}
    assert (await client.post(f"{OP}/listings/{slug}/take-down", headers=h, json=body)).is_success
    staff = await bearer_for_role(issuer, idp, migrator_engine, "agency_admin", live["agency"])
    client.cookies.clear()
    start = await client.post(f"/api/v1/listings/{listing}/photos", headers=staff["headers"])
    assert start.status_code == 201, start.text
    photo = start.json()["photo_id"]
    await media.put(f"uploads/{live['agency']}/{photo}", image_bytes(), "image/jpeg")
    done = await client.post(
        f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["headers"]
    )
    assert done.status_code == 200, done.text
    assert media.keys("public/") == set()


async def _workspace_state(
    engine: AsyncEngine, agency: UUID, status: str, advertising: str
) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE agencies SET status = :s, advertising_status = :a WHERE id = :i"),
            {"s": status, "a": advertising, "i": agency},
        )


@pytest.mark.parametrize(
    ("status", "advertising", "why"),
    [
        ("active", "approved", None),
        ("suspended", "approved", "suspended"),
        ("suspended", "waiting", "suspended"),
        ("active", "waiting", "waiting"),
        ("active", "refused", "refused"),
    ],
)
async def test_the_console_says_a_home_is_public_only_when_the_public_can_see_it(
    client: AsyncClient,
    migrator_engine: AsyncEngine,
    operator: dict[str, Any],
    status: str,
    advertising: str,
    why: str | None,
) -> None:
    """Spec 12, D89: one truth, `public_filter`, on every screen of the console."""
    live = await _live(migrator_engine)
    slug = live["slug"]
    await _report(client, slug, "scam", "a")
    await _workspace_state(migrator_engine, live["agency"], status, advertising)
    public = await client.get(f"{PUBLIC}/listings/{slug}")
    assert public.status_code == (200 if why is None else 410)

    async def said() -> list[str | None]:
        workspace = (await client.get(f"{OP}/workspaces/{live['agency']}")).json()
        [listed] = workspace["listings"]
        # The count on the page and the badge beside the home agree.
        assert workspace["live_listings"] == (1 if listed["not_public"] is None else 0)
        groups = (await client.get(f"{OP}/reports")).json()["items"]
        [group] = [g for g in groups if g["slug"] == slug]
        detail = (await client.get(f"{OP}/listings/{slug}")).json()
        [found] = (await client.get(f"{OP}/listings", params={"q": slug})).json()
        return [x["not_public"] for x in (listed, group, detail["listing"], found)]

    assert await said() == [why] * 4
    # Taken down as well: that is said first, whatever the state of its workspace.
    body = {"reason": "scam", "note": "seen"}
    r = await client.post(f"{OP}/listings/{slug}/take-down", json=body, headers=operator["h"])
    assert r.json()["listing"]["not_public"] == "taken_down"
    # The reports were resolved by it; the other three screens still agree.
    workspace = (await client.get(f"{OP}/workspaces/{live['agency']}")).json()
    assert workspace["listings"][0]["not_public"] == "taken_down"


async def test_two_dismissals_at_once_write_one_activity_row(
    client: AsyncClient, migrator_engine: AsyncEngine, operator: dict[str, Any]
) -> None:
    """X-2: the second press reads the reports as still open, waits, and finds none left."""
    live = await _live(migrator_engine)
    await _report(client, live["slug"], "scam", "a")
    async with migrator_engine.connect() as first:
        await first.execute(
            text(
                "UPDATE listing_reports SET resolved_at = now(), resolution = 'dismissed' "
                "WHERE listing_slug = :s"
            ),
            {"s": live["slug"]},
        )
        url = f"{OP}/listings/{live['slug']}/dismiss"
        second = asyncio.create_task(client.post(url, headers=operator["h"]))
        await asyncio.sleep(0.5)
        assert not second.done()
        await first.commit()
        r = await second
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "There are no open reports for this listing"
    assert await _audit(migrator_engine, live["listing"]) == []
