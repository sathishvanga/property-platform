import base64
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from fastapi import Request

from app.access.resources import require_resource, visible_ids
from app.access.service import audit, grant_membership
from app.applications import repository as applications_repo
from app.auth.deps import Ctx, UserCtx
from app.core.db import set_db_scope
from app.core.display import display_name
from app.core.errors import (
    TRY_AGAIN,
    BadRequest,
    Conflict,
    Forbidden,
    NotFound,
    RateLimited,
    Unauthorized,
)
from app.core.pagination import Page
from app.listings import repository as listings_repo
from app.notifications.service import PendingEmail
from app.properties import repository as property_repo
from app.viewings import notify
from app.viewings import repository as repo
from app.viewings.models import OPEN_VIEWING_STATUSES, OUTCOMES
from app.viewings.rules import (
    check_booking,
    check_phone,
    check_preferred_times,
    invalid,
    london_today,
)
from app.viewings.schemas import (
    CancelIn,
    OutcomeIn,
    PreferredTime,
    ScheduleIn,
    ViewingListItem,
    ViewingOut,
    ViewingRequesterOut,
    ViewingRequestIn,
    ViewingSummaryOut,
)

KIND = "viewing"
REQUEST_WINDOW_SECONDS = 3600
STAFF_CANCEL_REASONS = frozenset({"no_longer_available", "no_suitable_time", "other"})
REASON_NOT_AVAILABLE = "That cancellation reason is not available"


@dataclass(frozen=True)
class View:
    """What the caller may see and do on one viewing (spec 6.3)."""

    full: bool  # agency, owner or landlord of the property: address and internal notes
    manage: bool  # viewings.manage: contact details and the agency's actions
    own: bool  # the caller asked for this viewing
    can_request: bool  # holds viewings.request: confirms and cancels their own


def _now() -> datetime:
    return datetime.now(UTC)


async def view_for(ctx: Ctx, row: repo.ViewingRow) -> View:
    manage = ctx.has("viewings.manage")
    is_landlord = await property_repo.is_landlord_of(ctx.db, row.property_id, ctx.user_id)
    return View(
        full=manage or is_landlord,
        manage=manage,
        own=row.requester_user_id == ctx.user_id,
        can_request=ctx.has("viewings.request"),
    )


def build_out(row: repo.ViewingRow, view: View, now: datetime) -> ViewingOut:
    is_open = row.status in OPEN_VIEWING_STATUSES
    contact = (view.manage or view.own) and not row.requester_erased
    mine = view.own and view.can_request
    started = row.starts_at is not None and row.starts_at <= now
    return ViewingOut(
        id=row.id,
        listing_id=row.listing_id,
        property_id=row.property_id,
        headline=row.headline,
        address=row.property_address if view.full or row.status == "scheduled" else row.area_label,
        status=row.status,
        requester=ViewingRequesterOut(
            name=display_name(row.requester_name, erased=row.requester_erased),
            email=row.requester_email if contact else None,
            phone=row.requester_phone if contact else None,
        ),
        preferred_times=[PreferredTime.model_validate(p) for p in row.preferred_times],
        message=row.message,
        starts_at=row.starts_at,
        duration_minutes=row.duration_minutes,
        arrival_instructions=row.arrival_instructions,
        applicant_confirmed_at=row.applicant_confirmed_at,
        outcome_at=row.outcome_at,
        staff_note=row.staff_note if view.full else None,
        cancel_reason=row.cancel_reason,
        cancelled_at=row.cancelled_at,
        created_at=row.created_at,
        can_schedule=view.manage and is_open,
        can_confirm=mine and row.status == "scheduled" and row.applicant_confirmed_at is None,
        can_cancel=is_open and (view.manage or mine),
        can_record_outcome=view.manage
        and ((row.status == "scheduled" and started) or row.status in OUTCOMES),
    )


async def _audit(
    ctx: Ctx | UserCtx, agency_id: UUID, action: str, viewing_id: UUID, **metadata: object
) -> None:
    """Ids and codes only: never names, phone numbers, messages, notes or times (spec 10.1)."""
    await audit(
        ctx.db,
        agency_id=agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(viewing_id),
        metadata=dict(metadata) or None,
    )


def _request_key(user_id: UUID) -> str:
    return f"rl:viewing-user:{user_id}:{int(time.time() // REQUEST_WINDOW_SECONDS)}"


async def _check_request_limit(request: Request, user_id: UUID) -> None:
    """Refuse once the user has `viewing_request_rate_per_hour` successful requests this hour."""
    limit: int = request.app.state.settings.viewing_request_rate_per_hour
    used = await request.app.state.redis.get(_request_key(user_id))
    if used is not None and int(used) >= limit:
        raise RateLimited(headers={"Retry-After": str(REQUEST_WINDOW_SECONDS)})


async def count_request(request: Request, user_id: UUID) -> None:
    """Count one successful request (call after the commit; refusals do not use quota)."""
    key = _request_key(user_id)
    async with request.app.state.redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, REQUEST_WINDOW_SECONDS)
        await pipe.execute()


async def request_viewing(
    request: Request, user: UserCtx, slug: str, body: ViewingRequestIn
) -> tuple[ViewingOut, UUID, list[PendingEmail]]:
    """One transaction, in the listing's agency: the same listing gate and locks as applying
    (property, then listing), the applicant membership, the name and phone on the account, the
    viewing, its audit row and the managing side's entries. Returns the viewing, the workspace
    and the emails to send. The caller commits."""
    await _check_request_limit(request, user.user_id)
    check_preferred_times([(t.date, t.part) for t in body.preferred_times], london_today())
    check_phone(body.phone)
    db = user.db
    agency_id = await listings_repo.published_listing_agency(db, slug)
    if agency_id is None:
        raise NotFound("listing not found")
    await set_db_scope(db, agency_id=agency_id)
    unlocked = await applications_repo.get_listing_for_apply(db, slug, for_update=False)
    if unlocked is None:  # pragma: no cover - just checked
        raise NotFound("listing not found")
    await property_repo.lock_property(db, unlocked.property_id)
    listing = await applications_repo.get_listing_for_apply(db, slug, for_update=True)
    if listing is None or listing.status != "published":  # pragma: no cover - closed meanwhile
        raise NotFound("listing not found")
    if not listing.accepting_applications:
        raise Conflict("This listing is not accepting viewing requests")
    if await applications_repo.manages_listing(
        db, agency_id=agency_id, property_id=listing.property_id, user_id=user.user_id
    ):
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=user.user_id,
            action="viewing.request",
            outcome="denied",
            target_type="listing",
            target_id=str(listing.id),
            metadata={"reason": "manages_listing"},
        )
        await db.commit()
        raise Forbidden("You manage this property, so you cannot request a viewing of it")
    if await applications_repo.is_work_account(db, user.user_id):
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=user.user_id,
            action="viewing.request",
            outcome="denied",
            target_type="listing",
            target_id=str(listing.id),
            metadata={"reason": "work_account"},
        )
        await db.commit()
        raise Forbidden(
            "You are signed in with a work account. Use a personal account to request a viewing"
        )
    account = await applications_repo.get_user_for_apply(db, user.user_id)
    if account is None:  # pragma: no cover - the session's user always exists
        raise NotFound("user not found")
    if account.erased:
        raise Unauthorized()
    if await repo.has_open_viewing(db, listing.id, user.user_id):
        raise Conflict("You already have a viewing request for this listing")
    if await applications_repo.applicant_removed_by_staff(db, agency_id, user.user_id):
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=user.user_id,
            action="viewing.request",
            outcome="denied",
            target_type="listing",
            target_id=str(listing.id),
            metadata={"reason": "membership_removed"},
        )
        await db.commit()
        raise Forbidden("You cannot request a viewing with this agency")
    await grant_membership(
        db, agency_id=agency_id, user_id=user.user_id, role_key="applicant", invited_by=None
    )
    await applications_repo.set_user_name(db, user.user_id, body.full_name)
    if body.phone is not None:
        await repo.set_user_phone(db, user.user_id, body.phone)
    viewing_id = await repo.insert_viewing(
        db,
        {
            "agency_id": agency_id,
            "listing_id": listing.id,
            "property_id": listing.property_id,
            "requester_user_id": user.user_id,
            "preferred_times": [
                {"date": t.date.isoformat(), "part": t.part} for t in body.preferred_times
            ],
            "message": body.message,
        },
    )
    await _audit(user, agency_id, "viewing.request", viewing_id, listing_id=str(listing.id))
    row = await repo.get_viewing(db, viewing_id)
    if row is None:  # pragma: no cover - written in this transaction
        raise NotFound(f"{KIND} not found")
    view = View(full=False, manage=False, own=True, can_request=True)
    pending = await notify.requested(db, agency_id, viewing_id, actor=user.user_id)
    return build_out(row, view, _now()), agency_id, pending


async def get_visible(ctx: Ctx, viewing_id: UUID) -> repo.ViewingRow:
    await require_resource(ctx, KIND, viewing_id)
    row = await repo.get_viewing(ctx.db, viewing_id)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    return row


async def get_viewing_detail(ctx: Ctx, viewing_id: UUID) -> ViewingOut:
    row = await get_visible(ctx, viewing_id)
    return build_out(row, await view_for(ctx, row), _now())


async def schedule(ctx: Ctx, viewing_id: UUID, body: ScheduleIn) -> None:
    row = await get_visible(ctx, viewing_id)
    if row.status not in OPEN_VIEWING_STATUSES:
        raise Conflict("This viewing can no longer be booked")
    check_booking(body.starts_at, _now())
    booked = await repo.book(
        ctx.db,
        row,
        starts_at=body.starts_at,
        duration_minutes=body.duration_minutes,
        arrival_instructions=body.arrival_instructions,
        by=ctx.user_id,
    )
    if not booked:
        raise Conflict(TRY_AGAIN)
    action = "viewing.reschedule" if row.status == "scheduled" else "viewing.schedule"
    await _audit(ctx, ctx.agency_id, action, viewing_id)


async def confirm(ctx: Ctx, viewing_id: UUID) -> None:
    row = await get_visible(ctx, viewing_id)
    if row.requester_user_id != ctx.user_id:
        raise NotFound(f"{KIND} not found")
    if row.status != "scheduled":
        raise Conflict("Only a booked viewing can be confirmed")
    if not await repo.confirm(ctx.db, row):
        raise Conflict(TRY_AGAIN)
    await _audit(ctx, ctx.agency_id, "viewing.confirm", viewing_id)


async def cancel(ctx: Ctx, viewing_id: UUID, body: CancelIn) -> None:
    """The requester cancels with `applicant_cancelled`; viewings.manage with an agency reason.
    `listing_closed` is set only by closing the listing (app/viewings/cascade.py)."""
    row = await get_visible(ctx, viewing_id)
    mine = row.requester_user_id == ctx.user_id and ctx.has("viewings.request")
    if body.reason == "applicant_cancelled":
        allowed, note = mine, None
    else:
        staff = ctx.has("viewings.manage")
        allowed, note = staff and body.reason in STAFF_CANCEL_REASONS, body.note
    if not allowed:
        raise invalid("reason", REASON_NOT_AVAILABLE, body.reason)
    if row.status not in OPEN_VIEWING_STATUSES:
        raise Conflict("This viewing is already finished or cancelled")
    if not await repo.cancel(ctx.db, row, reason=body.reason, by=ctx.user_id, note=note):
        raise Conflict(TRY_AGAIN)
    await _audit(ctx, ctx.agency_id, "viewing.cancel", viewing_id, reason=body.reason)


async def record_outcome(ctx: Ctx, viewing_id: UUID, body: OutcomeIn) -> None:
    """Once the start time has passed; may be corrected later, never back to booked. A viewing
    already blanked by erasure or retention stays blank: a correction there drops the note."""
    row = await get_visible(ctx, viewing_id)
    if row.status not in ("scheduled", *OUTCOMES):
        raise Conflict("Only a booked viewing can have an outcome recorded")
    if row.starts_at is None or row.starts_at > _now():
        raise Conflict("You can record the outcome once the viewing time has passed")
    note = body.note if row.erased_at is None else None
    recorded = await repo.record_outcome(
        ctx.db, row, outcome=body.outcome, by=ctx.user_id, note=note
    )
    if not recorded:
        raise Conflict(TRY_AGAIN)
    await _audit(ctx, ctx.agency_id, "viewing.outcome", viewing_id, outcome=body.outcome)


SORT_GROUPS = (0, 1, 2)  # repository.SORT_GROUP: requested, scheduled, ended


def _encode_cursor(group: int, at: datetime, id_: UUID) -> str:
    raw = json.dumps([group, at.isoformat(), str(id_)]).encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_cursor(cursor: str | None) -> tuple[int, datetime, UUID] | None:
    if not cursor:
        return None
    try:
        group, at, id_ = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        if type(group) is not int or group not in SORT_GROUPS:
            raise ValueError("group")
        if not isinstance(at, str) or not isinstance(id_, str):
            raise ValueError("types")
        when = datetime.fromisoformat(at)
        if when.tzinfo is None:
            raise ValueError("naive time")
        return group, when.astimezone(UTC), UUID(id_)
    except (ValueError, TypeError, OverflowError) as exc:
        raise BadRequest("invalid cursor") from exc


async def list_viewings(
    ctx: Ctx,
    *,
    listing_id: UUID | None,
    property_id: UUID | None,
    status: str | None,
    outcome_needed: bool,
    limit: int,
    cursor: str | None,
) -> Page[ViewingListItem]:
    rows = await repo.list_viewings(
        ctx.db,
        visible=visible_ids(ctx, KIND),
        viewer_id=ctx.user_id,
        listing_id=listing_id,
        property_id=property_id,
        status=status,
        outcome_needed=outcome_needed,
        limit=limit + 1,
        after=_decode_cursor(cursor),
    )
    more = len(rows) > limit
    rows = rows[:limit]
    last = rows[-1] if rows else None
    next_cursor = _encode_cursor(last.sort_group, last.sort_at, last.id) if more and last else None
    manage, can_request, now = ctx.has("viewings.manage"), ctx.has("viewings.request"), _now()
    items = []
    for r in rows:
        mine = r.requester_user_id == ctx.user_id and can_request
        is_open = r.status in OPEN_VIEWING_STATUSES
        full = manage or r.viewer_is_landlord or r.status == "scheduled"
        items.append(
            ViewingListItem(
                id=r.id,
                listing_id=r.listing_id,
                property_id=r.property_id,
                headline=r.headline,
                address=r.property_address if full else r.area_label,
                requester_name=r.requester_name,
                status=r.status,
                starts_at=r.starts_at,
                duration_minutes=r.duration_minutes,
                arrival_instructions=r.arrival_instructions,
                applicant_confirmed=r.applicant_confirmed_at is not None,
                outcome_needed=r.status == "scheduled"
                and r.starts_at is not None
                and r.starts_at <= now,
                cancel_reason=r.cancel_reason,
                created_at=r.created_at,
                can_confirm=mine and r.status == "scheduled" and r.applicant_confirmed_at is None,
                can_cancel=is_open and (manage or mine),
            )
        )
    return Page[ViewingListItem](items=items, next_cursor=next_cursor)


async def get_summary(ctx: Ctx) -> ViewingSummaryOut:
    awaiting, outcome_needed = await repo.summary(ctx.db)
    return ViewingSummaryOut(awaiting_time=awaiting, outcome_needed=outcome_needed)
