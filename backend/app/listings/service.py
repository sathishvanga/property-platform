import asyncio
import logging
import secrets
import string
from datetime import datetime
from uuid import UUID

from fastapi.exceptions import RequestValidationError
from sqlalchemy import func

from app.access.own import require_own_resource
from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.auth.deps import Ctx
from app.core.db import set_db_scope
from app.core.errors import BadRequest, Conflict, NotFound, ProblemError
from app.core.images import ALLOWED_CONTENT_TYPES, MAX_UPLOAD_BYTES, InvalidImage, process_image
from app.core.media import MediaNotFound, MediaStore, MediaTooLarge
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.listings import repository as repo
from app.listings.media_keys import SIZES, private_key, public_key, public_url, upload_key
from app.listings.models import MAX_PHOTOS_PER_LISTING
from app.listings.schemas import (
    ListingIn,
    ListingModerationOut,
    ListingOut,
    ListingUpdate,
    PhotoOut,
    PhotoUploadOut,
    PresignedPostOut,
    PublicAgency,
    PublicListingOut,
    PublicPhoto,
)
from app.marketplace.rules import deposit_cap_message, england_deposit_cap
from app.marketplace.sync import lock_copy_row, sync_marketplace_listing
from app.properties import repository as property_repo
from app.properties.service import get_property_for_update
from app.viewings.cascade import cancel_open_viewings
from app.workspaces.advertising import require_can_advertise

log = logging.getLogger(__name__)

KIND = "listing"
SLUG_ALPHABET = string.ascii_letters + string.digits
SLUG_LENGTH = 12
WEBP = "image/webp"
# Public copies may be cached for at most an hour so a removed photo stops being served
# within the CDN TTL.
PUBLIC_CACHE_CONTROL = "public, max-age=3600"


class InvalidPhoto(ProblemError):
    """The upload is missing or is not an image we accept. The photo is marked rejected."""

    status, type_, title = 422, "invalid-photo", "Photo not accepted"


def new_slug() -> str:
    return "".join(secrets.choice(SLUG_ALPHABET) for _ in range(SLUG_LENGTH))


def postcode_district(postcode: str) -> str:
    """Outward code only: "E14 5AB" -> "E14" (postcodes are stored normalised)."""
    return postcode.split(" ", 1)[0]


def check_deposit(
    jurisdiction: str, deposit_pence: int | None, rent_pence: int, rent_frequency: str
) -> None:
    """England: at most 5 weeks' rent (6 weeks at £50,000 a year or more). Elsewhere the
    schema's not-negative check is the only rule (spec 5.4)."""
    if deposit_pence is None or jurisdiction != "england":
        return
    cap = england_deposit_cap(rent_pence, rent_frequency)
    if not cap.allows(deposit_pence, rent_pence, rent_frequency):
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("body", "deposit_pence"),
                    "msg": deposit_cap_message(cap),
                    "input": deposit_pence,
                }
            ]
        )


async def _audit(ctx: Ctx, action: str, listing_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(listing_id),
        metadata=dict(metadata) or None,
    )


async def _visible(ctx: Ctx, listing_id: UUID, action: str) -> None:
    """Resolver check; a landlord refused here (listings.manage_own) is audited as `action`."""
    await require_own_resource(ctx, KIND, listing_id, agency_wide="listings.manage", action=action)


async def _locked(ctx: Ctx, listing_id: UUID, action: str) -> repo.ListingRow:
    """Resolver check, then lock the property and the listing (always in that order)."""
    await _visible(ctx, listing_id, action)
    row = await repo.get_listing(ctx.db, listing_id)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    await get_property_for_update(ctx, row.property_id)
    locked = await repo.get_listing(ctx.db, listing_id, for_update=True)
    if locked is None:  # pragma: no cover - listings are never deleted
        raise NotFound(f"{KIND} not found")
    return locked


async def create_listing(ctx: Ctx, property_id: UUID, body: ListingIn) -> UUID:
    await require_own_resource(
        ctx, "property", property_id, agency_wide="listings.manage", action="listing.create"
    )
    prop = await get_property_for_update(ctx, property_id)
    if prop.archived_at is not None:
        raise Conflict("This property is archived")
    check_deposit(prop.jurisdiction, body.deposit_pence, body.rent_pence, body.rent_frequency)
    if await repo.has_open_listing(ctx.db, property_id):
        raise Conflict("This property already has a listing. Close it to start a new one.")
    listing_id = await repo.insert_listing(
        ctx.db,
        agency_id=ctx.agency_id,
        property_id=property_id,
        slug=new_slug(),
        values=body.model_dump(),
    )
    await _audit(ctx, "listing.create", listing_id, property_id=str(property_id))
    return listing_id


async def update_listing(ctx: Ctx, listing_id: UUID, body: ListingUpdate) -> None:
    row = await _locked(ctx, listing_id, "listing.update")
    if row.status == "closed":
        raise Conflict("This listing is closed")
    values = {k: v for k, v in body.model_dump(exclude_unset=True).items() if getattr(row, k) != v}
    if not values:
        return
    if values.keys() & {"deposit_pence", "rent_pence", "rent_frequency"}:
        prop = await property_repo.get_property(ctx.db, row.property_id)
        if prop is None:  # pragma: no cover - locked by _locked above
            raise NotFound("property not found")
        check_deposit(
            prop.jurisdiction,
            values.get("deposit_pence", row.deposit_pence),
            values.get("rent_pence", row.rent_pence),
            values.get("rent_frequency", row.rent_frequency),
        )
    if (
        row.status == "published"
        and "available_from" in values
        and not await repo.vacant_on(ctx.db, row.property_id, values["available_from"])
    ):
        raise Conflict("The property is let on that date. Choose a date when it is vacant.")
    await repo.update_listing(ctx.db, listing_id, values)
    await sync_marketplace_listing(ctx.db, listing_id)
    await _audit(ctx, "listing.update", listing_id, fields=sorted(values))


async def _copy_public(media: MediaStore, row: repo.ListingRow, photo_id: UUID) -> None:
    for size in SIZES:
        await media.copy(
            private_key(row.agency_id, row.id, photo_id, size),
            public_key(row.slug, photo_id, size),
            cache_control=PUBLIC_CACHE_CONTROL,
        )


def public_keys_for(slug: str, photo_ids: list[UUID]) -> list[str]:
    return [public_key(slug, photo_id, size) for photo_id in photo_ids for size in SIZES]


async def publish(ctx: Ctx, media: MediaStore, listing_id: UUID) -> None:
    """Checks, then copies every ready photo to the public prefix before the commit."""
    row = await _locked(ctx, listing_id, "listing.publish")
    if row.status != "draft":
        raise Conflict("Only a draft listing can be published")
    await require_can_advertise(ctx)
    prop = await property_repo.get_property(ctx.db, row.property_id)
    if prop is None or prop.archived_at is not None:
        raise Conflict("This property is archived")
    ready = [p for p in await repo.list_photos(ctx.db, [listing_id]) if p.status == "ready"]
    if not ready:
        raise Conflict("Add at least one photo before publishing")
    if not await repo.vacant_on(ctx.db, row.property_id, row.available_from):
        raise Conflict(
            "The property is let on the available-from date. Choose a date when it is vacant."
        )
    copied: list[UUID] = []
    try:
        for photo in ready:
            copied.append(photo.id)
            await _copy_public(media, row, photo.id)
    except MediaNotFound as exc:
        await delete_objects(media, public_keys_for(row.slug, copied))
        raise Conflict(
            f"Photo {copied[-1]} is missing from storage. Remove it and upload it again."
        ) from exc
    except Exception:
        await delete_objects(media, public_keys_for(row.slug, copied))
        raise
    await repo.update_listing(
        ctx.db, listing_id, {"status": "published", "published_at": func.now()}
    )
    await sync_marketplace_listing(ctx.db, listing_id)
    await _audit(ctx, "listing.publish", listing_id, photos=len(ready))


async def close(ctx: Ctx, listing_id: UUID) -> tuple[list[str], list[UUID]]:
    """Close the listing. Returns the public keys to delete after the commit, and the viewings
    it cancelled (the router tells their requesters)."""
    row = await _locked(ctx, listing_id, "listing.close")
    if row.status == "closed":
        raise Conflict("This listing is already closed")
    await repo.update_listing(
        ctx.db,
        listing_id,
        {"status": "closed", "closed_at": func.now(), "accepting_applications": False},
    )
    await sync_marketplace_listing(ctx.db, listing_id)
    cancelled = await cancel_open_viewings(
        ctx.db, agency_id=ctx.agency_id, listing_id=listing_id, actor_user_id=ctx.user_id
    )
    await _audit(ctx, "listing.close", listing_id, previous_status=row.status)
    if row.status != "published":
        return [], cancelled
    photos = await repo.list_photos(ctx.db, [listing_id])
    keys = public_keys_for(row.slug, [p.id for p in photos if p.status == "ready"])
    return keys, cancelled


async def start_photo_upload(ctx: Ctx, media: MediaStore, listing_id: UUID) -> PhotoUploadOut:
    row = await _locked(ctx, listing_id, "listing.photo_add")
    if row.status == "closed":
        raise Conflict("This listing is closed")
    if await repo.count_live_photos(ctx.db, listing_id) >= MAX_PHOTOS_PER_LISTING:
        raise Conflict(f"A listing can have at most {MAX_PHOTOS_PER_LISTING} photos")
    photo_id = await repo.insert_photo(ctx.db, agency_id=ctx.agency_id, listing_id=listing_id)
    post = media.presign_post(
        upload_key(ctx.agency_id, photo_id),
        max_bytes=MAX_UPLOAD_BYTES,
        content_types=ALLOWED_CONTENT_TYPES,
        expires=300,
    )
    return PhotoUploadOut(
        photo_id=photo_id, upload=PresignedPostOut(url=post.url, fields=post.fields)
    )


async def _rescope(ctx: Ctx) -> None:
    """Start a fresh transaction with the request's row-level security scope."""
    await set_db_scope(ctx.db, agency_id=ctx.agency_id, user_id=ctx.user_id)


async def complete_photo(
    ctx: Ctx, media: MediaStore, slots: asyncio.Semaphore, listing_id: UUID, photo_id: UUID
) -> PhotoOut:
    """Process the uploaded file. No row lock and no transaction is held while downloading,
    decoding or writing: check unlocked, end the transaction, do the I/O, then lock, re-check
    `pending` and record the result. On a missing or invalid upload the photo is marked
    rejected and `InvalidPhoto` is raised; the router commits that before answering 422."""
    await _visible(ctx, listing_id, "listing.photo_add")
    pre = await repo.get_listing(ctx.db, listing_id)
    photo = await repo.get_photo(ctx.db, listing_id, photo_id)
    if pre is None or photo is None:
        raise NotFound("photo not found")
    if pre.status == "closed":
        raise Conflict("This listing is closed")
    if photo.status != "pending":
        raise Conflict("This photo has already been processed")
    await ctx.db.commit()  # release the connection; the next statements start a new transaction

    source = upload_key(ctx.agency_id, photo_id)
    processed = None
    failure = ""
    try:
        data = await media.get(source)
        async with slots:
            processed = await asyncio.to_thread(process_image, data)
        for size, data_out in (("large", processed.large), ("thumb", processed.thumb)):
            await media.put(private_key(ctx.agency_id, listing_id, photo_id, size), data_out, WEBP)
    except InvalidImage as exc:
        failure = str(exc)
    except MediaTooLarge:
        failure = "The photo must be between 1 byte and 10 MB"
    except MediaNotFound:
        failure = "We could not find the uploaded photo. Upload it again."

    await _rescope(ctx)
    row = await _locked(ctx, listing_id, "listing.photo_add")
    current = await repo.get_photo(ctx.db, listing_id, photo_id, for_update=True)
    if current is None:
        raise NotFound("photo not found")
    if row.status == "closed":
        raise Conflict("This listing is closed")
    if current.status != "pending":  # someone else finished it meanwhile: report, change nothing
        return _photo_out(media, ctx.agency_id, current)
    if processed is None:
        await repo.set_photo_rejected(ctx.db, photo_id)
        await delete_objects(media, [source])
        raise InvalidPhoto(failure)
    await repo.set_photo_ready(ctx.db, photo_id, processed.width, processed.height)
    if row.status == "published":
        # A taken-down listing has no public photos until it is restored. The copy row lock
        # makes a concurrent take-down wait, so it also removes what is copied here.
        await lock_copy_row(ctx.db, listing_id)
        if not await repo.open_moderations(ctx.db, [listing_id]):
            await _copy_public(media, row, photo_id)
        await sync_marketplace_listing(ctx.db, listing_id)
    await _audit(ctx, "listing.photo_add", listing_id, photo_id=str(photo_id))
    await delete_objects(media, [source])
    ready = repo.PhotoRow(
        photo_id, listing_id, current.position, "ready", processed.width, processed.height
    )
    return _photo_out(media, ctx.agency_id, ready)


async def reorder_photos(ctx: Ctx, listing_id: UUID, photo_ids: list[UUID]) -> None:
    row = await _locked(ctx, listing_id, "listing.update")
    if row.status == "closed":
        raise Conflict("This listing is closed")
    photos = await repo.list_photos(ctx.db, [listing_id])
    live = [p for p in photos if p.status != "rejected"]
    if len(photo_ids) != len(set(photo_ids)) or set(photo_ids) != {p.id for p in live}:
        raise BadRequest("Send every photo of the listing exactly once")
    # Rejected photos keep places after the live ones; the unique index is deferred to commit.
    order = photo_ids + [p.id for p in photos if p.status == "rejected"]
    for position, pid in enumerate(order):
        await repo.set_photo_position(ctx.db, pid, position)
    await sync_marketplace_listing(ctx.db, listing_id)
    await _audit(ctx, "listing.update", listing_id, fields=["photo_order"])


async def delete_photo(ctx: Ctx, listing_id: UUID, photo_id: UUID) -> list[str]:
    """Delete the photo row. Returns every object key to delete after the commit."""
    row = await _locked(ctx, listing_id, "listing.photo_remove")
    if row.status == "closed":
        raise Conflict("This listing is closed")
    photo = await repo.get_photo(ctx.db, listing_id, photo_id, for_update=True)
    if photo is None:
        raise NotFound("photo not found")
    if row.status == "published" and photo.status == "ready":
        ready = [p for p in await repo.list_photos(ctx.db, [listing_id]) if p.status == "ready"]
        if len(ready) <= 1:
            raise Conflict("A published listing needs at least one photo")
    await repo.delete_photo(ctx.db, photo_id)
    await sync_marketplace_listing(ctx.db, listing_id)
    await _audit(ctx, "listing.photo_remove", listing_id, photo_id=str(photo_id))
    keys = [upload_key(ctx.agency_id, photo_id)]
    keys += [private_key(ctx.agency_id, listing_id, photo_id, size) for size in SIZES]
    keys += public_keys_for(row.slug, [photo_id])
    return keys


async def delete_objects(media: MediaStore, keys: list[str]) -> None:
    """After the commit: delete objects. A failure is logged, never raised."""
    for key in keys:
        try:
            await media.delete(key)
        except Exception as exc:  # noqa: BLE001 - best effort; the database is the record
            log.error(
                "photo object delete failed",
                extra={"fields": {"key": key, "error_type": type(exc).__name__}},
            )


def _photo_out(media: MediaStore, agency_id: UUID, p: repo.PhotoRow) -> PhotoOut:
    ready = p.status == "ready"
    return PhotoOut(
        id=p.id,
        position=p.position,
        status=p.status,
        width=p.width,
        height=p.height,
        thumb_url=media.presign_get(private_key(agency_id, p.listing_id, p.id, "thumb"))
        if ready
        else None,
        large_url=media.presign_get(private_key(agency_id, p.listing_id, p.id, "large"))
        if ready
        else None,
    )


def _listing_out(
    media: MediaStore,
    row: repo.ListingRow,
    photos: list[repo.PhotoRow],
    moderations: dict[UUID, tuple[str, datetime]],
) -> ListingOut:
    taken_down = moderations.get(row.id)
    return ListingOut(
        id=row.id,
        property_id=row.property_id,
        property_address=row.property_address,
        slug=row.slug,
        status=row.status,
        headline=row.headline,
        description=row.description,
        area_label=row.area_label,
        rent_pence=row.rent_pence,
        rent_frequency=row.rent_frequency,
        deposit_pence=row.deposit_pence,
        available_from=row.available_from,
        accepting_applications=row.accepting_applications,
        published_at=row.published_at,
        closed_at=row.closed_at,
        photos=[_photo_out(media, row.agency_id, p) for p in photos if p.listing_id == row.id],
        apply_path=f"/apply/{row.slug}",
        moderation=ListingModerationOut(reason=taken_down[0], hidden_at=taken_down[1])
        if taken_down
        else None,
    )


async def view_listing(ctx: Ctx, media: MediaStore, listing_id: UUID) -> ListingOut:
    """GET /listings/{id}: the detail, with a refused landlord audited as `listing.view`."""
    await _visible(ctx, listing_id, "listing.view")
    return await get_listing_detail(ctx, media, listing_id)


async def get_listing_detail(ctx: Ctx, media: MediaStore, listing_id: UUID) -> ListingOut:
    await require_resource(ctx, KIND, listing_id)
    row = await repo.get_listing(ctx.db, listing_id)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    photos = await repo.list_photos(ctx.db, [listing_id])
    return _listing_out(media, row, photos, await repo.open_moderations(ctx.db, [listing_id]))


def _cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    ts, id_ = decode_cursor(cursor)
    try:
        return ts, UUID(id_)
    except ValueError as exc:
        raise BadRequest("invalid cursor") from exc


async def list_listings(
    ctx: Ctx,
    media: MediaStore,
    *,
    property_id: UUID | None,
    status: str | None,
    limit: int,
    cursor: str | None,
) -> Page[ListingOut]:
    rows = await repo.list_listings(
        ctx.db,
        visible=visible_ids(ctx, KIND),
        property_id=property_id,
        status=status,
        limit=limit + 1,
        after=_cursor(cursor),
    )
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    photos = await repo.list_photos(ctx.db, [r.id for r in rows])
    moderations = await repo.open_moderations(ctx.db, [r.id for r in rows])
    items = [_listing_out(media, r, photos, moderations) for r in rows]
    return Page[ListingOut](items=items, next_cursor=next_cursor)


def to_public(
    row: repo.PublicListingRow, photos: list[repo.PhotoRow], base_url: str
) -> PublicListingOut:
    return PublicListingOut(
        slug=row.slug,
        agency=PublicAgency(name=row.agency_public_label, slug=row.agency_slug),
        headline=row.headline,
        description=row.description,
        area_label=row.area_label,
        postcode_district=postcode_district(row.postcode),
        property_type=row.property_type,
        bedrooms=row.bedrooms,
        bathrooms=row.bathrooms,
        furnishing=row.furnishing,
        rent_pence=row.rent_pence,
        rent_frequency=row.rent_frequency,
        deposit_pence=row.deposit_pence,
        available_from=row.available_from,
        accepting_applications=row.accepting_applications,
        photos=[
            PublicPhoto(
                large_url=public_url(base_url, row.slug, p.id, "large"),
                thumb_url=public_url(base_url, row.slug, p.id, "thumb"),
                width=p.width or 0,
                height=p.height or 0,
            )
            for p in photos
            if p.status == "ready"
        ],
    )
