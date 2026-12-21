"""The public copy matches the source after every trigger in spec 5.2, and the rebuild."""

import asyncio
import uuid
from datetime import date
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.db import set_db_scope
from app.listings import service as listings_service
from app.marketplace import moderation
from app.marketplace.operators import OperatorCtx
from app.marketplace.sync import rebuild_agency, rebuild_marketplace, sync_marketplace_listing
from tests.auth_helpers import login_with_role
from tests.factories import (
    create_agency,
    create_listing,
    create_listing_photo,
    create_postcode_sector,
    create_property,
    create_user,
    marketplace_row,
    new_sector,
    postcode_in,
    sync_listing,
    take_down_row,
)
from tests.fakes import FakeIdentityProvider, FakeMediaStore
from tests.image_factory import image_bytes
from tests.oidc_fakes import FakeCognito

pytestmark = pytest.mark.integration
AVAILABLE = date(2027, 1, 15)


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


async def _photo(
    engine: AsyncEngine, media: FakeMediaStore, agency: UUID, listing: UUID, position: int = 0
) -> UUID:
    photo = await create_listing_photo(engine, agency, listing, position=position)
    for size in ("large", "thumb"):
        await media.put(f"private/{agency}/{listing}/{photo}/{size}.webp", b"img", "image/webp")
    return photo


async def _published(
    client: AsyncClient,
    staff: dict[str, Any],
    engine: AsyncEngine,
    media: FakeMediaStore,
    *,
    postcode: str = "E14 5AB",
    town: str = "London",
    **listing: Any,
) -> tuple[UUID, UUID, UUID]:
    """(property, listing, photo): a listing published through the API."""
    agency = staff["agency"]
    prop = await create_property(engine, agency, postcode=postcode, town=town, bedrooms=2)
    body = {
        "headline": "Bright two-bed flat",
        "description": "A bright flat.",
        "area_label": "Headingley",
        "rent_pence": 145000,
        "rent_frequency": "monthly",
        "available_from": AVAILABLE.isoformat(),
        **listing,
    }
    r = await client.post(f"/api/v1/properties/{prop}/listing", headers=staff["h"], json=body)
    assert r.status_code == 201, r.text
    listing_id = UUID(r.json()["id"])
    assert await marketplace_row(engine, listing_id) is None  # drafts are never copied
    photo = await _photo(engine, media, agency, listing_id)
    r = await client.post(f"/api/v1/listings/{listing_id}/publish", headers=staff["h"])
    assert r.status_code == 200, r.text
    return prop, listing_id, photo


async def test_publish_copies_public_fields_only(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    sector = new_sector()
    town = f"Testtown {uuid.uuid4().hex[:6]}"
    await create_postcode_sector(migrator_engine, sector, town=town, lat=53.82, lng=-1.58)
    _, listing, photo = await _published(
        client,
        staff,
        migrator_engine,
        media,
        postcode=postcode_in(sector),
        town="Property Town",
        rent_pence=30000,
        rent_frequency="weekly",
        deposit_pence=150000,
    )
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None
    assert row["agency_id"] == staff["agency"]
    assert row["postcode_district"] == sector.split(" ")[0]
    assert row["postcode_sector"] == sector
    assert (row["sector_lat"], row["sector_lng"]) == (53.82, -1.58)
    assert row["town"] == town  # the sector's town wins over the property's
    assert (row["rent_pence"], row["rent_frequency"], row["rent_pcm_pence"]) == (
        30000,
        "weekly",
        130000,
    )
    assert row["deposit_pence"] == 150000
    assert row["advertiser_label"].startswith("Agency ")  # the factory's public label
    assert row["photos"] == [{"id": str(photo), "width": 1600, "height": 1067}]
    assert (row["hidden_at"], row["hidden_reason"]) == (None, None)
    assert row["published_at"] is not None


async def test_unknown_sector_keeps_the_property_town_and_no_position(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    sector = new_sector()  # never loaded into postcode_sectors
    _, listing, _ = await _published(
        client, staff, migrator_engine, media, postcode=postcode_in(sector), town="Leeds"
    )
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None
    assert (row["town"], row["sector_lat"], row["sector_lng"]) == ("Leeds", None, None)


async def test_listing_edits_photos_and_close_keep_the_copy_in_step(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    _, listing, first = await _published(client, staff, migrator_engine, media)
    h = staff["h"]
    r = await client.patch(
        f"/api/v1/listings/{listing}",
        headers=h,
        json={"headline": "New headline", "accepting_applications": False},
    )
    assert r.status_code == 200, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["headline"] == "New headline"
    assert row["accepting_applications"] is False

    # A second photo: start the upload, put the file where the browser would, complete it.
    started = await client.post(f"/api/v1/listings/{listing}/photos", headers=h)
    assert started.status_code == 201, started.text
    second = UUID(started.json()["photo_id"])
    await media.put(started.json()["upload"]["fields"]["key"], image_bytes(), "image/jpeg")
    done = await client.post(f"/api/v1/listings/{listing}/photos/{second}/complete", headers=h)
    assert done.status_code == 200, done.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and [p["id"] for p in row["photos"]] == [str(first), str(second)]

    r = await client.put(
        f"/api/v1/listings/{listing}/photos/order",
        headers=h,
        json={"photo_ids": [str(second), str(first)]},
    )
    assert r.status_code == 200, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and [p["id"] for p in row["photos"]] == [str(second), str(first)]

    r = await client.delete(f"/api/v1/listings/{listing}/photos/{second}", headers=h)
    assert r.status_code == 204, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and [p["id"] for p in row["photos"]] == [str(first)]

    r = await client.post(f"/api/v1/listings/{listing}/close", headers=h)
    assert r.status_code == 200, r.text
    assert await marketplace_row(migrator_engine, listing) is None


async def test_property_edits_and_archive_update_every_listing_of_the_property(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    sector = new_sector()
    town = f"Testtown {uuid.uuid4().hex[:6]}"
    await create_postcode_sector(migrator_engine, sector, town=town)
    prop, listing, _ = await _published(client, staff, migrator_engine, media)
    h = staff["h"]
    r = await client.patch(
        f"/api/v1/properties/{prop}",
        headers=h,
        json={
            "postcode": postcode_in(sector),
            "bedrooms": 4,
            "bathrooms": 2,
            "property_type": "house",
            "furnishing": "unfurnished",
        },
    )
    assert r.status_code == 200, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None
    assert (row["postcode_sector"], row["town"], row["bedrooms"], row["bathrooms"]) == (
        sector,
        town,
        4,
        2,
    )
    assert (row["property_type"], row["furnishing"]) == ("house", "unfurnished")

    # A reference change touches nothing public; the copy row is left as it was.
    before = row["updated_at"]
    r = await client.patch(f"/api/v1/properties/{prop}", headers=h, json={"reference": "R-1"})
    assert r.status_code == 200, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["updated_at"] == before

    # Archive needs the listing closed first; the copy is already gone and stays gone.
    await client.post(f"/api/v1/listings/{listing}/close", headers=h)
    r = await client.post(f"/api/v1/properties/{prop}/archive", headers=h)
    assert r.status_code == 200, r.text
    assert await marketplace_row(migrator_engine, listing) is None


async def test_workspace_public_label_change_relabels_its_listings(
    client: AsyncClient,
    cognito: FakeCognito,
    idp: FakeIdentityProvider,
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    owner = await login_with_role(client, cognito, idp, migrator_engine, "owner_landlord")
    owner["h"] = {"X-CSRF-Token": owner["csrf"]}
    _, listing, _ = await _published(client, owner, migrator_engine, media)
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["advertiser_label"] == "Private landlord"
    r = await client.patch(
        "/api/v1/workspaces/current", headers=owner["h"], json={"name": "Renamed only"}
    )
    assert r.status_code == 200, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["advertiser_label"] == "Private landlord"
    r = await client.patch(
        "/api/v1/workspaces/current", headers=owner["h"], json={"public_label": "J. Smith"}
    )
    assert r.status_code == 200, r.text
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["advertiser_label"] == "J. Smith"


async def test_a_failing_sync_rolls_the_change_back(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, listing, _ = await _published(client, staff, migrator_engine, media)

    async def broken(db: AsyncSession, listing_id: UUID) -> None:
        raise RuntimeError("sync failed")

    monkeypatch.setattr(listings_service, "sync_marketplace_listing", broken)
    r = await client.patch(
        f"/api/v1/listings/{listing}", headers=staff["h"], json={"headline": "Lost"}
    )
    assert r.status_code == 500  # the last-resort handler; the transaction never commits
    async with migrator_engine.connect() as conn:
        headline = (
            await conn.execute(text("SELECT headline FROM listings WHERE id = :l"), {"l": listing})
        ).scalar_one()
    assert headline == "Bright two-bed flat"
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["headline"] == "Bright two-bed flat"


async def test_sync_never_deletes_another_agencys_row(migrator_engine: AsyncEngine) -> None:
    a, b = await create_agency(migrator_engine), await create_agency(migrator_engine)
    listing_b = await create_listing(
        migrator_engine, b, await create_property(migrator_engine, b), status="published"
    )
    await create_listing_photo(migrator_engine, b, listing_b)
    await sync_listing(migrator_engine, b, listing_b)
    assert await marketplace_row(migrator_engine, listing_b) is not None
    # Scoped to agency A the listing is invisible, which looks like "not published": the delete
    # is limited to A's rows, so B's row survives.
    await sync_listing(migrator_engine, a, listing_b)
    assert await marketplace_row(migrator_engine, listing_b) is not None


async def test_rebuild_adds_updates_removes_and_is_idempotent(
    migrator_engine: AsyncEngine, app_engine: AsyncEngine
) -> None:
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    live = await create_listing(migrator_engine, agency, prop, status="published")
    await create_listing_photo(migrator_engine, agency, live)
    stale = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    await sync_listing(migrator_engine, agency, stale)
    drifted = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    await sync_listing(migrator_engine, agency, drifted)
    async with migrator_engine.begin() as conn:
        await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)})
        # Closed behind the copy's back, and a copy row edited by hand.
        await conn.execute(
            text("UPDATE listings SET status = 'closed', closed_at = now() WHERE id = :l"),
            {"l": stale},
        )
        await conn.execute(
            text("UPDATE marketplace_listings SET headline = 'Tampered' WHERE listing_id = :l"),
            {"l": drifted},
        )

    async def rebuild() -> dict[str, int]:
        async with AsyncSession(app_engine) as db:
            async with db.begin():
                await db.execute(
                    text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency)}
                )
                return (await rebuild_agency(db, agency)).as_dict()

    assert await rebuild() == {"added": 1, "updated": 1, "removed": 1}
    assert await rebuild() == {"added": 0, "updated": 0, "removed": 0}
    assert await marketplace_row(migrator_engine, live) is not None
    assert await marketplace_row(migrator_engine, stale) is None
    row = await marketplace_row(migrator_engine, drifted)
    assert row is not None and row["headline"] == "Bright two-bed flat near the river"
    # The whole-database rebuild (the command) is idempotent too.
    await rebuild_marketplace(app_engine)
    assert (await rebuild_marketplace(app_engine)).as_dict() == {
        "added": 0,
        "updated": 0,
        "removed": 0,
    }


async def test_rebuild_keeps_a_take_down(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    operator = await create_user(migrator_engine)
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO listing_moderation (listing_id, slug, agency_id, reason, note, "
                "operator_user_id) SELECT id, slug, agency_id, 'scam', 'Fake', :o "
                "FROM listings WHERE id = :l"
            ),
            {"l": listing, "o": operator},
        )
    await sync_listing(migrator_engine, agency, listing)
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None and row["hidden_reason"] == "scam" and row["hidden_at"] is not None


async def test_updated_at_moves_only_on_a_real_change(migrator_engine: AsyncEngine) -> None:
    agency = await create_agency(migrator_engine)
    listing = await create_listing(
        migrator_engine, agency, await create_property(migrator_engine, agency), status="published"
    )
    await create_listing_photo(migrator_engine, agency, listing)
    await sync_listing(migrator_engine, agency, listing)
    first = await marketplace_row(migrator_engine, listing)
    assert first is not None

    # Nothing changed: the guard leaves the row (and updated_at) alone.
    await sync_listing(migrator_engine, agency, listing)
    again = await marketplace_row(migrator_engine, listing)
    assert again is not None and again["updated_at"] == first["updated_at"]

    # A public field changed: the row is rewritten and updated_at moves.
    async with migrator_engine.begin() as conn:
        await conn.execute(
            text("UPDATE listings SET headline = 'Changed headline' WHERE id = :l"),
            {"l": listing},
        )
    await sync_listing(migrator_engine, agency, listing)
    changed = await marketplace_row(migrator_engine, listing)
    assert changed is not None and changed["headline"] == "Changed headline"
    assert changed["updated_at"] > first["updated_at"]


@pytest.mark.parametrize("action", ["take_down", "restore"])
async def test_an_agency_edit_racing_a_moderation_action_never_undoes_it(
    app_engine: AsyncEngine, migrator_engine: AsyncEngine, action: str
) -> None:
    """Two sessions: the operator action is in flight (not yet committed) while the agency's
    sync runs. The sync must wait for it and then copy the committed moderation state; before
    the fix its upsert overwrote hidden_at with what it had read before the action committed."""
    agency = await create_agency(migrator_engine)
    prop = await create_property(migrator_engine, agency)
    listing = await create_listing(migrator_engine, agency, prop, status="published")
    operator = await create_user(migrator_engine)
    if action == "restore":
        await take_down_row(migrator_engine, agency, listing, operator)
    else:
        await sync_listing(migrator_engine, agency, listing)
    row = await marketplace_row(migrator_engine, listing)
    assert row is not None
    slug = row["slug"]

    async with AsyncSession(app_engine) as op_db:
        await op_db.begin()
        ctx = OperatorCtx(user_id=operator, permissions=frozenset(), db=op_db, auth=None)  # type: ignore[arg-type]
        if action == "take_down":
            await moderation.take_down(ctx, slug, reason="scam", note="Fake")
        else:
            await moderation.restore(ctx, FakeMediaStore(), slug, note="Fine")

        async def agency_edit() -> None:
            async with AsyncSession(app_engine) as db:
                async with db.begin():
                    await set_db_scope(db, agency_id=agency)
                    await sync_marketplace_listing(db, listing)

        edit = asyncio.create_task(agency_edit())
        await asyncio.sleep(0.5)
        assert not edit.done()  # waiting on the operator's lock
        await op_db.commit()
        await asyncio.wait_for(edit, timeout=10)

    row = await marketplace_row(migrator_engine, listing)
    assert row is not None
    if action == "take_down":
        assert (row["hidden_at"] is not None, row["hidden_reason"]) == (True, "scam")
    else:
        assert (row["hidden_at"], row["hidden_reason"]) == (None, None)
