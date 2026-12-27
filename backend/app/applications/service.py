import time
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.resources import require_resource, visible_ids
from app.access.service import audit, grant_membership
from app.applications import notify
from app.applications import repository as repo
from app.applications.models import OPEN_APPLICATION_STATUSES
from app.applications.schemas import (
    ApplicationListItem,
    ApplicationOut,
    ApplicationPersonOut,
    ApplicationViewingOut,
    ApplyIn,
    CheckIn,
    CheckOut,
    CheckTypeOut,
    DecisionOut,
)
from app.auth.deps import Ctx, UserCtx
from app.core.db import set_db_scope
from app.core.display import display_email, display_name
from app.core.errors import (
    BadRequest,
    Conflict,
    Forbidden,
    NotFound,
    RateLimited,
    Unauthorized,
)
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.listings import repository as listings_repo
from app.notifications.service import PendingEmail
from app.properties import repository as property_repo
from app.viewings import repository as viewings_repo

KIND = "application"
APPLY_WINDOW_SECONDS = 3600


@dataclass(frozen=True)
class Viewer:
    """What the caller may see and do on one application."""

    applicant_view: bool  # reduced view: no checks, no internal reason, area instead of address
    can_review: bool
    can_decide: bool
    can_withdraw: bool


def decide_allowed(ctx: Ctx, *, approval_authority: str, is_landlord: bool) -> bool:
    """The decide rule (spec section 3), on top of `applications.decide`: agency roles (they
    hold `applications.review`) decide only when the property's authority is `agency`; a
    landlord of the property decides only when it is `landlord`. In a self-managed workspace
    the authority is always `landlord`, and the owner (who also reviews) decides as a landlord
    of the property."""
    if not ctx.has("applications.decide"):
        return False
    if ctx.has("applications.review") and ctx.agency_kind == "agency":
        return approval_authority == "agency"
    return approval_authority == "landlord" and is_landlord


def _applicant_view(ctx: Ctx, *, is_landlord: bool) -> bool:
    """Decided per record: the full view needs `applications.review` or being a landlord of
    the application's property. Anyone else who can see it (a person on it) gets the reduced
    view, whatever their active membership (a landlord can also apply elsewhere)."""
    return not (ctx.has("applications.review") or is_landlord)


async def viewer_for(ctx: Ctx, row: repo.ApplicationRow) -> Viewer:
    is_open = row.status in OPEN_APPLICATION_STATUSES
    is_landlord = await property_repo.is_landlord_of(ctx.db, row.property_id, ctx.user_id)
    return Viewer(
        applicant_view=_applicant_view(ctx, is_landlord=is_landlord),
        can_review=is_open and ctx.has("applications.review"),
        can_decide=is_open
        and decide_allowed(ctx, approval_authority=row.approval_authority, is_landlord=is_landlord),
        can_withdraw=is_open and ctx.has("applications.apply") and row.lead_user_id == ctx.user_id,
    )


async def _audit(ctx: Ctx, action: str, application_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(application_id),
        metadata=dict(metadata) or None,
    )


def _apply_key(user_id: UUID) -> str:
    return f"rl:apply-user:{user_id}:{int(time.time() // APPLY_WINDOW_SECONDS)}"


async def _check_apply_limit(request: Request, user_id: UUID) -> None:
    """Refuse once the user has `apply_rate_per_hour` successful submissions this hour."""
    limit: int = request.app.state.settings.apply_rate_per_hour
    used = await request.app.state.redis.get(_apply_key(user_id))
    if used is not None and int(used) >= limit:
        raise RateLimited(headers={"Retry-After": str(APPLY_WINDOW_SECONDS)})


async def count_apply(request: Request, user_id: UUID) -> None:
    """Count one successful submission (call after the commit; refusals do not use quota)."""
    key = _apply_key(user_id)
    async with request.app.state.redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, APPLY_WINDOW_SECONDS)
        await pipe.execute()


async def is_own_listing(user: UserCtx, slug: str) -> bool:
    db = user.db
    agency_id = await listings_repo.published_listing_agency(db, slug)
    if agency_id is None:
        raise NotFound("listing not found")
    await set_db_scope(db, agency_id=agency_id)
    listing = await repo.get_listing_for_apply(db, slug, for_update=False)
    if listing is None:  # pragma: no cover - just checked
        raise NotFound("listing not found")
    return await repo.manages_listing(
        db, agency_id=agency_id, property_id=listing.property_id, user_id=user.user_id
    )


async def apply(
    request: Request, user: UserCtx, slug: str, body: ApplyIn
) -> tuple[ApplicationOut, UUID, list[PendingEmail]]:
    """One transaction: lock the property then the listing (the order every staff path uses),
    add the applicant membership, the application, its people and their pending checks, audit,
    and tell those who handle it. Returns the application, the workspace and the emails to
    send. The caller commits."""
    await _check_apply_limit(request, user.user_id)
    db = user.db
    agency_id = await listings_repo.published_listing_agency(db, slug)
    if agency_id is None:
        raise NotFound("listing not found")
    await set_db_scope(db, agency_id=agency_id)
    unlocked = await repo.get_listing_for_apply(db, slug, for_update=False)
    if unlocked is None:  # pragma: no cover - just checked
        raise NotFound("listing not found")
    await property_repo.lock_property(db, unlocked.property_id)
    listing = await repo.get_listing_for_apply(db, slug, for_update=True)
    if listing is None or listing.status != "published":  # pragma: no cover - closed meanwhile
        raise NotFound("listing not found")
    if not listing.accepting_applications:
        raise Conflict("This listing is not accepting applications")
    if await repo.manages_listing(
        db, agency_id=agency_id, property_id=listing.property_id, user_id=user.user_id
    ):
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=user.user_id,
            action="application.submit",
            outcome="denied",
            target_type="listing",
            target_id=str(listing.id),
            metadata={"reason": "manages_listing"},
        )
        await db.commit()
        raise Forbidden("You manage this property, so you cannot apply for it")
    if await repo.is_work_account(db, user.user_id):
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=user.user_id,
            action="application.submit",
            outcome="denied",
            target_type="listing",
            target_id=str(listing.id),
            metadata={"reason": "work_account"},
        )
        await db.commit()
        raise Forbidden("You are signed in with a work account. Use a personal account to apply")
    if await repo.has_open_application(db, listing.id, user.user_id):
        raise Conflict("You already have an open application for this listing")
    account = await repo.get_user_for_apply(db, user.user_id)
    if account is None:  # pragma: no cover - the session's user always exists
        raise NotFound("user not found")
    if account.erased:
        raise Unauthorized()
    lead_email = account.email.lower()
    others = [j.email for j in body.joint_applicants] + [o.email for o in body.occupiers]
    if lead_email in others:
        raise BadRequest("Another person on the application cannot use your email address")

    if await repo.applicant_removed_by_staff(db, agency_id, user.user_id):
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=user.user_id,
            action="application.submit",
            outcome="denied",
            target_type="listing",
            target_id=str(listing.id),
            metadata={"reason": "membership_removed"},
        )
        await db.commit()
        raise Forbidden("You cannot apply to this agency")
    await grant_membership(
        db, agency_id=agency_id, user_id=user.user_id, role_key="applicant", invited_by=None
    )
    await repo.set_user_name(db, user.user_id, body.lead.full_name)
    application_id = await repo.insert_application(
        db,
        {
            "agency_id": agency_id,
            "listing_id": listing.id,
            "property_id": listing.property_id,
            "lead_user_id": user.user_id,
            "move_in_date": body.move_in_date,
            "children_count": body.children_count,
            "has_pets": body.has_pets,
            "pets_detail": body.pets_detail,
            "message": body.message,
        },
    )
    people: list[tuple[UUID, str]] = []

    async def add(kind: str, **values: object) -> None:
        person_id = await repo.insert_person(
            db, {"agency_id": agency_id, "application_id": application_id, "kind": kind, **values}
        )
        people.append((person_id, kind))

    await add(
        "lead",
        user_id=user.user_id,
        full_name=body.lead.full_name,
        email=lead_email,
        employment_status=body.lead.employment_status,
        annual_income_pence=body.lead.annual_income_pence,
    )
    for j in body.joint_applicants:
        await add(
            "joint_applicant",
            full_name=j.full_name,
            email=j.email,
            employment_status=j.employment_status,
            annual_income_pence=j.annual_income_pence,
        )
    for o in body.occupiers:
        await add("occupier", full_name=o.full_name, email=o.email)
    checks = 0
    for check_type in await repo.list_check_types(db):
        for person_id, kind in people:
            if check_type.applies_to == "applicants" and kind == "occupier":
                continue
            await repo.insert_pending_check(
                db, agency_id=agency_id, person_id=person_id, check_type_id=check_type.id
            )
            checks += 1
    await audit(
        db,
        agency_id=agency_id,
        actor_user_id=user.user_id,
        action="application.submit",
        outcome="allowed",
        target_type=KIND,
        target_id=str(application_id),
        metadata={"listing_id": str(listing.id), "people": len(people), "checks": checks},
    )
    row = await repo.get_application(db, application_id)
    if row is None:  # pragma: no cover - written in this transaction
        raise NotFound(f"{KIND} not found")
    viewer = Viewer(applicant_view=True, can_review=False, can_decide=False, can_withdraw=True)
    pending = await notify.received(db, agency_id, application_id, actor=user.user_id)
    return await build_out(db, row, viewer), agency_id, pending


def missing_checks(row: repo.ApplicationRow, checks: list[repo.CheckRow]) -> list[repo.CheckRow]:
    """The required checks that still stand in the way of approving, in display order."""
    return [
        c
        for c in checks
        if row.jurisdiction in c.required_in and c.status not in ("passed", "not_required")
    ]


async def _public_slug(db: AsyncSession, row: repo.ApplicationRow) -> str | None:
    """The listing's slug while anyone can open it (published, in a workspace that may
    advertise)."""
    if row.listing_status != "published":
        return None
    public = await listings_repo.published_listing_agency(db, row.listing_slug)
    return row.listing_slug if public is not None else None


async def build_out(db: AsyncSession, row: repo.ApplicationRow, viewer: Viewer) -> ApplicationOut:
    erased_app = row.erased_at is not None
    checks = [] if viewer.applicant_view else await repo.list_checks(db, row.id)
    people = []
    for p in await repo.list_people(db, row.id):
        erased = erased_app or p.user_erased or p.full_name == ""
        people.append(
            ApplicationPersonOut(
                id=p.id,
                kind=p.kind,
                full_name=display_name(p.full_name, erased=erased),
                email=display_email(p.email, erased=erased),
                employment_status=p.employment_status,
                annual_income_pence=p.annual_income_pence,
                checks=[
                    CheckOut(
                        check_type_key=c.check_type_key,
                        name=c.name,
                        required=row.jurisdiction in c.required_in,
                        status=c.status,
                        checked_by_name=c.checked_by_name,
                        checked_at=c.checked_at,
                        note=c.note,
                        follow_up_on=c.follow_up_on,
                    )
                    for c in checks
                    if c.person_id == p.id
                ],
            )
        )
    decision = None
    if row.decided_at is not None:
        decision = DecisionOut(
            decided_at=row.decided_at,
            decided_by_name=None if viewer.applicant_view else row.decided_by_name,
            reason=None if viewer.applicant_view else row.decision_reason,
        )
    latest = await viewings_repo.latest_for_application(
        db, listing_id=row.listing_id, user_id=row.lead_user_id
    )
    viewing = None
    if latest is not None:
        viewing = ApplicationViewingOut(
            starts_at=latest.starts_at,
            status=latest.status,
            note=None if viewer.applicant_view else latest.staff_note,
        )
    return ApplicationOut(
        id=row.id,
        listing_id=row.listing_id,
        property_id=row.property_id,
        property_address=row.area_label if viewer.applicant_view else row.property_address,
        headline=row.headline,
        status=row.status,
        move_in_date=row.move_in_date,
        children_count=row.children_count,
        has_pets=row.has_pets,
        pets_detail=row.pets_detail,
        message=row.message,
        created_at=row.created_at,
        people=people,
        decision=decision,
        viewing=viewing,
        can_review=viewer.can_review,
        can_decide=viewer.can_decide,
        can_withdraw=viewer.can_withdraw,
        tenancy_id=None
        if viewer.applicant_view
        else await repo.tenancy_for_application(db, row.id),
        missing_checks=list(dict.fromkeys(c.name for c in missing_checks(row, checks)))
        if row.status in OPEN_APPLICATION_STATUSES
        else [],
        listing_slug=await _public_slug(db, row),
    )


async def get_visible(
    ctx: Ctx, application_id: UUID, *, for_update: bool = False
) -> repo.ApplicationRow:
    await require_resource(ctx, KIND, application_id)
    row = await repo.get_application(ctx.db, application_id, for_update=for_update)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    return row


async def get_application_detail(ctx: Ctx, application_id: UUID) -> ApplicationOut:
    row = await get_visible(ctx, application_id)
    return await build_out(ctx.db, row, await viewer_for(ctx, row))


async def withdraw(ctx: Ctx, application_id: UUID) -> None:
    row = await get_visible(ctx, application_id, for_update=True)
    if row.lead_user_id != ctx.user_id:
        raise NotFound(f"{KIND} not found")
    if not await repo.withdraw(ctx.db, application_id):
        raise Conflict("This application can no longer be withdrawn")
    await _audit(ctx, "application.withdraw", application_id, previous_status=row.status)


async def record_check(
    ctx: Ctx, application_id: UUID, person_id: UUID, check_type_key: str, body: CheckIn
) -> tuple[CheckOut, list[PendingEmail]]:
    """Returns the check, and the emails telling the landlords who decide that nothing stands in
    the way any more, when this was the last required check."""
    row = await get_visible(ctx, application_id, for_update=True)
    if row.status not in OPEN_APPLICATION_STATUSES:
        raise Conflict("Checks can only be recorded while the application is open")
    if not await repo.person_in_application(ctx.db, application_id, person_id):
        raise NotFound("person not found")
    before = missing_checks(row, await repo.list_checks(ctx.db, application_id))
    recorded = await repo.record_check(
        ctx.db,
        person_id=person_id,
        check_type_key=check_type_key,
        status=body.status,
        checked_by=ctx.user_id,
        note=body.note,
        follow_up_on=body.follow_up_on,
    )
    if not recorded:
        raise NotFound("This check does not apply to this person")
    await repo.mark_under_review(ctx.db, application_id)
    await _audit(
        ctx,
        "application.check",
        application_id,
        person_id=str(person_id),
        check_type=check_type_key,
        status=body.status,
    )
    checks = await repo.list_checks(ctx.db, application_id)
    ready = before and not missing_checks(row, checks)
    pending = await notify.ready(ctx, application_id) if ready else []
    check = next(
        c for c in checks if c.person_id == person_id and c.check_type_key == check_type_key
    )
    out = CheckOut(
        check_type_key=check.check_type_key,
        name=check.name,
        required=row.jurisdiction in check.required_in,
        status=check.status,
        checked_by_name=check.checked_by_name,
        checked_at=check.checked_at,
        note=check.note,
        follow_up_on=check.follow_up_on,
    )
    return out, pending


def _cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    ts, id_ = decode_cursor(cursor)
    try:
        return ts, UUID(id_)
    except ValueError as exc:
        raise BadRequest("invalid cursor") from exc


async def list_applications(
    ctx: Ctx, *, property_id: UUID | None, status: str | None, limit: int, cursor: str | None
) -> Page[ApplicationListItem]:
    rows = await repo.list_applications(
        ctx.db,
        visible=visible_ids(ctx, KIND),
        viewer_id=ctx.user_id,
        property_id=property_id,
        status=status,
        limit=limit + 1,
        after=_cursor(cursor),
    )
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    items = [
        ApplicationListItem(
            id=r.id,
            listing_id=r.listing_id,
            property_id=r.property_id,
            property_address=r.area_label
            if _applicant_view(ctx, is_landlord=r.viewer_is_landlord)
            else r.property_address,
            headline=r.headline,
            lead_name=r.lead_name,
            status=r.status,
            created_at=r.created_at,
        )
        for r in rows
    ]
    return Page[ApplicationListItem](items=items, next_cursor=next_cursor)


async def list_check_types(user: UserCtx) -> list[CheckTypeOut]:
    return [
        CheckTypeOut(key=c.key, name=c.name, applies_to=c.applies_to, required_in=c.required_in)
        for c in await repo.list_check_types(user.db)
    ]
