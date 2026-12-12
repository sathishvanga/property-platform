import asyncio
import threading
import time
from io import BytesIO
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.images import ALLOWED_CONTENT_TYPES, MAX_UPLOAD_BYTES
from app.core.media import MediaTooLarge
from tests.auth_helpers import login_with_role
from tests.factories import (
    audit_rows,
    create_listing,
    create_listing_photo,
    create_property,
    random_slug,
)
from tests.fakes import FakeIdentityProvider, FakeMediaStore
from tests.image_factory import has_gps, image_bytes, jpeg_with_gps_and_orientation
from tests.oidc_fakes import FakeCognito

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


async def _listing(engine: AsyncEngine, agency: UUID, **kw: Any) -> UUID:
    return await create_listing(engine, agency, await create_property(engine, agency), **kw)


async def _photo_status(engine: AsyncEngine, photo: UUID) -> str | None:
    async with engine.connect() as conn:
        status: str | None = (
            await conn.execute(
                text("SELECT status FROM listing_photos WHERE id = :p"), {"p": photo}
            )
        ).scalar_one_or_none()
    return status


async def _start(client: AsyncClient, staff: dict[str, Any], listing: UUID) -> dict[str, Any]:
    r = await client.post(f"/api/v1/listings/{listing}/photos", headers=staff["h"])
    assert r.status_code == 201, r.text
    body: dict[str, Any] = r.json()
    return body


async def test_upload_pipeline_strips_metadata_and_keeps_keys_server_side(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    listing = await _listing(migrator_engine, agency)
    start = await _start(client, staff, listing)
    photo = start["photo_id"]
    key = f"uploads/{agency}/{photo}"
    assert start["upload"]["fields"]["key"] == key
    assert media.posts == [(key, MAX_UPLOAD_BYTES, ALLOWED_CONTENT_TYPES, 300)]

    await media.put(key, jpeg_with_gps_and_orientation(200, 100), "image/jpeg")
    r = await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["h"])
    assert r.status_code == 200, r.text
    out = r.json()
    # Orientation 6 rotates the 200x100 image to 100x200.
    assert (out["status"], out["width"], out["height"]) == ("ready", 100, 200)
    assert out["thumb_url"].startswith(
        f"https://media.test/get/private/{agency}/{listing}/{photo}/"
    )
    assert media.keys() == {
        f"private/{agency}/{listing}/{photo}/large.webp",
        f"private/{agency}/{listing}/{photo}/thumb.webp",
    }
    large = media.objects[f"private/{agency}/{listing}/{photo}/large.webp"]
    assert large[1] == "image/webp" and not has_gps(large[0])
    with Image.open(BytesIO(large[0])) as im:
        assert im.format == "WEBP" and not im.getexif()
    added = (await audit_rows(migrator_engine, agency, "listing.photo_add"))[-1]
    assert added["metadata"] == {"photo_id": photo}
    again = await client.post(
        f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["h"]
    )
    assert again.status_code == 409


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (b"%PDF-1.4 not an image", "JPEG, PNG or WebP"),
        # 48 megapixels: over the 40 MP decompression-bomb limit.
        (image_bytes(8000, 6000, fmt="PNG", mode="1"), "40 megapixels"),
        (None, "Upload it again"),
    ],
    ids=["not_an_image", "too_many_pixels", "never_uploaded"],
)
async def test_invalid_or_missing_upload_is_rejected_with_422(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
    payload: bytes | None,
    message: str,
) -> None:
    agency = staff["agency"]
    listing = await _listing(migrator_engine, agency)
    photo = (await _start(client, staff, listing))["photo_id"]
    if payload is not None:
        await media.put(f"uploads/{agency}/{photo}", payload, "image/png")
    r = await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["h"])
    assert r.status_code == 422
    assert r.json()["type"] == "invalid-photo" and message in r.json()["detail"]
    assert await _photo_status(migrator_engine, UUID(photo)) == "rejected"
    assert media.keys() == set()


async def test_photo_completed_on_a_published_listing_goes_public(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    slug = random_slug()
    listing = await _listing(migrator_engine, agency, status="published", slug=slug)
    photo = (await _start(client, staff, listing))["photo_id"]
    await media.put(f"uploads/{agency}/{photo}", image_bytes(), "image/jpeg")
    r = await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["h"])
    assert r.status_code == 200
    assert media.keys("public/") == {
        f"public/{slug}/{photo}/large.webp",
        f"public/{slug}/{photo}/thumb.webp",
    }


async def test_photo_limit_and_closed_listing(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    listing = await _listing(migrator_engine, agency)
    for position in range(20):
        await create_listing_photo(migrator_engine, agency, listing, position=position)
    full = await client.post(f"/api/v1/listings/{listing}/photos", headers=staff["h"])
    assert full.status_code == 409 and "20" in full.json()["detail"]
    closed = await _listing(migrator_engine, agency, status="closed")
    r = await client.post(f"/api/v1/listings/{closed}/photos", headers=staff["h"])
    assert r.status_code == 409


async def test_reorder_and_delete(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    slug = random_slug()
    listing = await _listing(migrator_engine, agency, status="published", slug=slug)
    a = await create_listing_photo(migrator_engine, agency, listing, position=0)
    b = await create_listing_photo(migrator_engine, agency, listing, position=1)
    rejected = await create_listing_photo(
        migrator_engine, agency, listing, position=2, status="rejected"
    )
    r = await client.put(
        f"/api/v1/listings/{listing}/photos/order",
        headers=staff["h"],
        json={"photo_ids": [str(b), str(a)]},
    )
    assert r.status_code == 200, r.text
    assert [(p["id"], p["position"]) for p in r.json()["photos"]] == [
        (str(b), 0),
        (str(a), 1),
        (str(rejected), 2),
    ]
    partial = await client.put(
        f"/api/v1/listings/{listing}/photos/order", headers=staff["h"], json={"photo_ids": [str(a)]}
    )
    assert partial.status_code == 400

    for size in ("large", "thumb"):
        await media.put(f"public/{slug}/{a}/{size}.webp", b"x", "image/webp")
        await media.put(f"private/{agency}/{listing}/{a}/{size}.webp", b"x", "image/webp")
    d = await client.delete(f"/api/v1/listings/{listing}/photos/{a}", headers=staff["h"])
    assert d.status_code == 204
    assert media.keys() == set() and await _photo_status(migrator_engine, a) is None
    removed = (await audit_rows(migrator_engine, agency, "listing.photo_remove"))[-1]
    assert removed["metadata"] == {"photo_id": str(a)}
    last = await client.delete(f"/api/v1/listings/{listing}/photos/{b}", headers=staff["h"])
    assert last.status_code == 409  # a published listing keeps at least one photo
    assert (
        await client.delete(f"/api/v1/listings/{listing}/photos/{a}", headers=staff["h"])
    ).status_code == 404


async def test_photo_endpoints_answer_503_without_a_bucket(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine, settings: Any
) -> None:
    listing = await _listing(migrator_engine, staff["agency"])
    settings.media_bucket = ""
    r = await client.post(f"/api/v1/listings/{listing}/photos", headers=staff["h"])
    assert r.status_code == 503
    assert (await client.get(f"/api/v1/listings/{listing}")).status_code == 200


async def test_oversized_upload_is_rejected_with_422(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agency = staff["agency"]
    listing = await _listing(migrator_engine, agency)
    photo = (await _start(client, staff, listing))["photo_id"]
    await media.put(f"uploads/{agency}/{photo}", b"x", "image/png")

    async def too_large(key: str, *, max_bytes: int = 0) -> bytes:
        raise MediaTooLarge(key)

    monkeypatch.setattr(media, "get", too_large)
    r = await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["h"])
    assert r.status_code == 422 and r.json()["type"] == "invalid-photo"
    assert await _photo_status(migrator_engine, UUID(photo)) == "rejected"
    assert media.keys() == set()  # the upload is deleted, nothing is published


async def test_public_copies_are_only_processed_sizes_with_short_cache(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    slug = random_slug()
    listing = await _listing(migrator_engine, agency, status="published", slug=slug)
    photo = (await _start(client, staff, listing))["photo_id"]
    await media.put(f"uploads/{agency}/{photo}", image_bytes(), "image/jpeg")
    await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["h"])
    for key in media.keys("public/"):
        assert key.endswith(".webp") and media.objects[key][1] == "image/webp"
        assert media.cache_controls[key] == "public, max-age=3600"
    assert not any(k.startswith("uploads/") for k in media.keys("public/"))


async def test_closed_listing_photos_are_read_only(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
) -> None:
    agency = staff["agency"]
    listing = await _listing(migrator_engine, agency, status="closed")
    a = await create_listing_photo(migrator_engine, agency, listing, position=0)
    b = await create_listing_photo(migrator_engine, agency, listing, position=1)
    pending = await create_listing_photo(
        migrator_engine, agency, listing, position=2, status="pending"
    )
    await media.put(f"private/{agency}/{listing}/{a}/large.webp", b"x", "image/webp")
    h = staff["h"]
    base = f"/api/v1/listings/{listing}/photos"
    responses = [
        await client.put(
            f"{base}/order", headers=h, json={"photo_ids": [str(b), str(a), str(pending)]}
        ),
        await client.delete(f"{base}/{a}", headers=h),
        await client.post(f"{base}/{pending}/complete", headers=h),
    ]
    assert [r.status_code for r in responses] == [409, 409, 409]
    assert await _photo_status(migrator_engine, a) == "ready"
    assert await _photo_status(migrator_engine, pending) == "pending"
    assert media.keys("private/") == {f"private/{agency}/{listing}/{a}/large.webp"}


async def test_complete_holds_no_row_locks_while_processing(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agency = staff["agency"]
    prop = await create_property(migrator_engine, agency)
    listing = await create_listing(migrator_engine, agency, prop)
    photo = (await _start(client, staff, listing))["photo_id"]
    await media.put(f"uploads/{agency}/{photo}", image_bytes(), "image/jpeg")
    inside, release = threading.Event(), threading.Event()
    from app.core import images

    real = images.process_image

    def slow(data: bytes) -> Any:
        inside.set()
        release.wait(10)
        return real(data)

    monkeypatch.setattr("app.listings.service.process_image", slow)
    task = asyncio.create_task(
        client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["h"])
    )
    for _ in range(200):
        if inside.is_set():
            break
        await asyncio.sleep(0.05)
    assert inside.is_set()
    try:
        async with migrator_engine.begin() as conn:
            await conn.execute(
                text("SELECT id FROM listings WHERE id = :i FOR UPDATE NOWAIT"), {"i": listing}
            )
            await conn.execute(
                text("SELECT id FROM properties WHERE id = :i FOR UPDATE NOWAIT"), {"i": prop}
            )
    except DBAPIError as exc:  # pragma: no cover - only on a regression
        pytest.fail(f"row lock held during processing: {exc}")
    finally:
        release.set()
    r = await task
    assert r.status_code == 200, r.text


async def test_processing_runs_off_the_loop_with_at_most_two_at_once(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agency = staff["agency"]
    listing = await _listing(migrator_engine, agency)
    photos = [(await _start(client, staff, listing))["photo_id"] for _ in range(3)]
    for p in photos:
        await media.put(f"uploads/{agency}/{p}", image_bytes(), "image/jpeg")
    from app.core import images

    real = images.process_image
    state = {"now": 0, "max": 0}
    threads: set[int] = set()
    guard = threading.Lock()

    def slow(data: bytes) -> Any:
        with guard:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
            threads.add(threading.get_ident())
        time.sleep(0.3)
        try:
            return real(data)
        finally:
            with guard:
                state["now"] -= 1

    monkeypatch.setattr("app.listings.service.process_image", slow)
    rs = await asyncio.gather(
        *[
            client.post(f"/api/v1/listings/{listing}/photos/{p}/complete", headers=staff["h"])
            for p in photos
        ]
    )
    assert [r.status_code for r in rs] == [200, 200, 200]
    assert state["max"] == 2
    assert threading.get_ident() not in threads


async def test_rejection_survives_a_failing_upload_delete(
    client: AsyncClient,
    staff: dict[str, Any],
    migrator_engine: AsyncEngine,
    media: FakeMediaStore,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agency = staff["agency"]
    listing = await _listing(migrator_engine, agency)
    photo = (await _start(client, staff, listing))["photo_id"]
    await media.put(f"uploads/{agency}/{photo}", b"%PDF not an image", "image/png")

    async def boom(key: str) -> None:
        raise RuntimeError("s3 down")

    monkeypatch.setattr(media, "delete", boom)
    r = await client.post(f"/api/v1/listings/{listing}/photos/{photo}/complete", headers=staff["h"])
    assert r.status_code == 422 and r.json()["type"] == "invalid-photo"
    assert await _photo_status(migrator_engine, UUID(photo)) == "rejected"


async def test_rejected_photos_do_not_count_towards_the_limit(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    listing = await _listing(migrator_engine, agency)
    for position in range(19):
        await create_listing_photo(migrator_engine, agency, listing, position=position)
    await create_listing_photo(migrator_engine, agency, listing, position=19, status="rejected")
    assert (
        await client.post(f"/api/v1/listings/{listing}/photos", headers=staff["h"])
    ).status_code == 201
    assert (
        await client.post(f"/api/v1/listings/{listing}/photos", headers=staff["h"])
    ).status_code == 409


async def test_photo_of_another_listing_is_not_found(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    mine = await _listing(migrator_engine, agency)
    other = await _listing(migrator_engine, agency)
    photo = await create_listing_photo(migrator_engine, agency, other, status="pending")
    h = staff["h"]
    done = await client.post(f"/api/v1/listings/{mine}/photos/{photo}/complete", headers=h)
    gone = await client.delete(f"/api/v1/listings/{mine}/photos/{photo}", headers=h)
    assert (done.status_code, gone.status_code) == (404, 404)
    assert await _photo_status(migrator_engine, photo) == "pending"


async def test_deleting_a_non_ready_photo_of_a_published_listing_is_allowed(
    client: AsyncClient, staff: dict[str, Any], migrator_engine: AsyncEngine
) -> None:
    agency = staff["agency"]
    listing = await _listing(migrator_engine, agency, status="published", slug=random_slug())
    await create_listing_photo(migrator_engine, agency, listing, position=0)
    pending = await create_listing_photo(
        migrator_engine, agency, listing, position=1, status="pending"
    )
    rejected = await create_listing_photo(
        migrator_engine, agency, listing, position=2, status="rejected"
    )
    for photo in (pending, rejected):
        r = await client.delete(f"/api/v1/listings/{listing}/photos/{photo}", headers=staff["h"])
        assert r.status_code == 204
