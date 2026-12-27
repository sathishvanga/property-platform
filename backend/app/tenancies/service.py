import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import repository as access_repo
from app.access.resources import require_resource, visible_ids
from app.access.service import (
    audit,
    grant_membership,
    invite_listed_person,
    invite_member,
    lock_agency_members,
)
from app.agreements import repository as agreements_repo
from app.agreements.models import CLOSED_STATUSES, RELEASED_STATUSES
from app.agreements.service import create_for_tenancy
from app.agreements.workflow import close_agreement
from app.auth.deps import Ctx
from app.auth.idp import IdentityProvider
from app.core.display import display_email, display_name
from app.core.errors import BadRequest, Conflict, NotFound
from app.core.media import MediaStore
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.listings.media_keys import SIZES, public_key
from app.marketplace.sync import sync_marketplace_listing
from app.properties import repository as property_repo
from app.properties.address import one_line_address
from app.properties.service import get_property_for_update
from app.rent.charges import restore_after_end, reverse_after_end
from app.tenancies import repository as repo
from app.tenancies.schemas import (
    TenancyEndIn,
    TenancyListItem,
    TenancyOut,
    TenancyTenantOut,
    TenancyUpdate,
    TenantIn,
)
from app.viewings.cascade import cancel_open_viewings
from app.viewings.rules import london_today

log = logging.getLogger(__name__)

KIND = "tenancy"
FROZEN_WHEN_ACTIVE = ("start_date", "end_date", "rent_pence", "rent_frequency")
OVERLAP_MESSAGE = "This tenancy overlaps another active tenancy on the property"
CANCELLED_MESSAGE = "This draft tenancy was cancelled and cannot be changed"
AGREEMENT_NOT_COMPLETED = "The tenancy agreement must be completed before the tenancy can start"
TENANTS_LOCKED = (
    "The tenants cannot change once the agreement has been sent for signing. Upload a new "
    "version of the agreement first. If the agreement is completed, cancel this draft tenancy "
    "and create a new one."
)
DRAFT_CANCEL_REASON = "The draft tenancy was cancelled"
END_OVERLAPS = "Another tenancy on this property starts by then. Choose an earlier last day."
CANCEL_OVERLAPS = "The end cannot be cancelled: another tenancy on this property starts after it"
NOT_SCHEDULED = "This tenancy has no scheduled end"
RENEWED_END = "This tenancy was renewed: its end is set by the renewal"


@dataclass(frozen=True)
class TenantSpec:
    user_id: UUID | None
    full_name: str | None  # required when user_id is None
    email: str | None  # required when user_id is None
    is_lead: bool


@dataclass
class ActivationResult:
    """Public photo keys to delete after the commit (listings closed by the activation)."""

    public_keys: list[str] = field(default_factory=list)
    # The renewed tenancy whose live notice this activation withdrew (the router tells people).
    notice_withdrawn_on: UUID | None = None
    # Viewings of the closed listings that were cancelled (the router tells their requesters).
    cancelled_viewings: list[UUID] = field(default_factory=list)


def specs_from(tenants: list[TenantIn]) -> list[TenantSpec]:
    return [TenantSpec(t.user_id, t.full_name, t.email, t.is_lead) for t in tenants]


async def _audit(ctx: Ctx, action: str, target_id: UUID, **metadata: object) -> None:
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(target_id),
        metadata=dict(metadata) or None,
    )


async def _check_tenants(ctx: Ctx, tenants: list[TenantSpec]) -> None:
    if tenants and sum(t.is_lead for t in tenants) != 1:
        raise BadRequest("Choose exactly one lead tenant")
    user_ids = [t.user_id for t in tenants if t.user_id is not None]
    emails = [t.email.lower() for t in tenants if t.user_id is None and t.email]
    if len(user_ids) != len(set(user_ids)) or len(emails) != len(set(emails)):
        raise BadRequest("The same person is listed twice")
    if any(t.user_id is None and not (t.full_name and t.email) for t in tenants):
        raise BadRequest("A new tenant needs a full name and an email address")
    members = await repo.agency_member_ids(ctx.db, ctx.agency_id, user_ids)
    if set(user_ids) - members:
        raise BadRequest("Choose tenants who already have access, or invite them")


async def _insert_tenants(ctx: Ctx, tenancy_id: UUID, tenants: list[TenantSpec]) -> None:
    for t in tenants:
        await repo.insert_tenant(
            ctx.db,
            agency_id=ctx.agency_id,
            tenancy_id=tenancy_id,
            user_id=t.user_id,
            invite_full_name=None if t.user_id else t.full_name,
            invite_email=None if t.user_id else t.email,
            is_lead=t.is_lead,
        )


async def create_draft_tenancy(
    ctx: Ctx,
    *,
    property_id: UUID,
    start_date: date,
    end_date: date | None,
    rent_pence: int,
    rent_frequency: str,
    notice_period_days: int,
    tenants: list[TenantSpec],
    application_id: UUID | None = None,
    renews_tenancy_id: UUID | None = None,
) -> UUID:
    """Create a draft tenancy with its tenants. Locks the property row; refuses archived ones.
    `renews_tenancy_id` links a renewal (spec 9, D1)."""
    prop = await get_property_for_update(ctx, property_id)
    if prop.archived_at is not None:
        raise Conflict("This property is archived")
    if end_date is not None and end_date <= start_date:
        raise BadRequest("The end date must be after the start date")
    await _check_tenants(ctx, tenants)
    tenancy_id = await repo.insert_tenancy(
        ctx.db,
        agency_id=ctx.agency_id,
        values={
            "property_id": property_id,
            "application_id": application_id,
            "start_date": start_date,
            "end_date": end_date,
            "rent_pence": rent_pence,
            "rent_frequency": rent_frequency,
            "notice_period_days": notice_period_days,
            "renews_tenancy_id": renews_tenancy_id,
        },
    )
    await _insert_tenants(ctx, tenancy_id, tenants)
    await create_for_tenancy(
        ctx,
        tenancy_id=tenancy_id,
        jurisdiction=prop.jurisdiction,
        approval_authority=prop.approval_authority,
    )
    await _audit(
        ctx,
        "tenancy.create",
        tenancy_id,
        property_id=str(property_id),
        application_id=str(application_id) if application_id else None,
        tenants=len(tenants),
    )
    return tenancy_id


ARCHIVED = "This tenancy is archived and cannot be changed"


def refuse_archived(row: repo.TenancyRow) -> None:
    """Spec 9, D16: an archived tenancy is read-only."""
    if row.archived_at is not None:
        raise Conflict(ARCHIVED)


async def _locked(ctx: Ctx, tenancy_id: UUID) -> repo.TenancyRow:
    """Resolver check, then lock the property and the tenancy (always in that order)."""
    await require_resource(ctx, KIND, tenancy_id)
    row = await repo.get_tenancy(ctx.db, tenancy_id)
    if row is None:  # deleted between the resolver check and this read
        raise NotFound(f"{KIND} not found")
    await get_property_for_update(ctx, row.property_id)
    locked = await repo.get_tenancy(ctx.db, tenancy_id, for_update=True)
    if locked is None:  # a concurrent draft delete committed first
        raise NotFound(f"{KIND} not found")
    return locked


async def update_tenancy(ctx: Ctx, tenancy_id: UUID, body: TenancyUpdate) -> None:
    row = await _locked(ctx, tenancy_id)
    sent = body.model_dump(exclude_unset=True)
    changed = {k: v for k, v in sent.items() if getattr(row, k) != v}
    if not changed:
        return
    if row.status == "ended":
        raise Conflict("This tenancy has ended and cannot be changed")
    if row.status == "cancelled":
        raise Conflict(CANCELLED_MESSAGE)
    frozen = sorted(set(changed) & set(FROZEN_WHEN_ACTIVE))
    if row.status == "active" and frozen:
        raise Conflict(
            "Rent, rent frequency, start date and end date cannot change once a tenancy is "
            "active. End it and create a new tenancy instead."
        )
    start = changed.get("start_date", row.start_date)
    end = changed["end_date"] if "end_date" in changed else row.end_date
    if end is not None and end <= start:
        raise BadRequest("The end date must be after the start date")
    await repo.update_tenancy(ctx.db, tenancy_id, changed)
    await _audit(ctx, "tenancy.update", tenancy_id, fields=sorted(changed))


def _person_key(user_id: UUID | None, email: str | None) -> str:
    return f"user:{user_id}" if user_id else f"email:{(email or '').lower()}"


async def set_tenants(ctx: Ctx, tenancy_id: UUID, tenants: list[TenantSpec]) -> None:
    """Draft: replace the whole list. Active: only the lead may change (same people)."""
    row = await _locked(ctx, tenancy_id)
    if row.status == "ended":
        raise Conflict("This tenancy has ended and cannot be changed")
    if row.status == "cancelled":
        raise Conflict(CANCELLED_MESSAGE)
    if row.status == "draft":
        agreement_id = await agreements_repo.open_agreement_id(ctx.db, tenancy_id)
        agreement = (
            await agreements_repo.get_agreement(ctx.db, agreement_id, for_update=True)
            if agreement_id
            else None
        )
        if agreement is not None and (
            agreement.status in RELEASED_STATUSES or agreement.status == "completed"
        ):
            raise Conflict(TENANTS_LOCKED)
        await _check_tenants(ctx, tenants)
        await repo.delete_tenants(ctx.db, tenancy_id)
        await _insert_tenants(ctx, tenancy_id, tenants)
        await _audit(ctx, "tenancy.update", tenancy_id, fields=["tenants"])
        return
    current = await repo.list_tenants(ctx.db, tenancy_id)
    by_key = {_person_key(t.user_id, t.invite_email): t for t in current}
    wanted = {_person_key(t.user_id, t.email): t for t in tenants}
    if set(by_key) != set(wanted) or sum(t.is_lead for t in tenants) != 1:
        raise Conflict(
            "Only the lead tenant can change on an active tenancy. End it and create a new "
            "tenancy to change who the tenants are."
        )
    new_lead = next(by_key[k] for k, t in wanted.items() if t.is_lead)
    if not new_lead.is_lead:
        await repo.set_lead(ctx.db, tenancy_id, new_lead.id)
        await _audit(ctx, "tenancy.update", tenancy_id, fields=["lead_tenant"])


def _public_keys(closed: list[repo.ClosedListing]) -> list[str]:
    return [
        public_key(c.slug, photo_id, size)
        for c in closed
        if c.was_published
        for photo_id in c.ready_photo_ids
        for size in SIZES
    ]


async def activate(ctx: Ctx, idp: IdentityProvider, tenancy_id: UUID) -> ActivationResult:
    """Validate everything first, then send all invites, then write. A refused invite commits
    the session (its own denied audit row), so no tenancy writes may precede any invite.

    A renewal (spec 9, D3, D4) also locks the tenancy it renews, after this one (D24); that
    tenancy's end is written after the invites and before `mark_active`, and the deposit is
    copied after it."""
    from app.move_out import renewals  # noqa: PLC0415 - import cycle

    row = await _locked(ctx, tenancy_id)
    if row.status != "draft":
        raise Conflict("Only a draft tenancy can be activated")
    agreement_id = await agreements_repo.open_agreement_id(ctx.db, tenancy_id)
    agreement = (
        await agreements_repo.get_agreement(ctx.db, agreement_id, for_update=True)
        if agreement_id
        else None
    )
    if agreement is None or agreement.status != "completed":
        raise Conflict(AGREEMENT_NOT_COMPLETED)
    prop = await property_repo.get_property(ctx.db, row.property_id)
    if prop is None or prop.archived_at is not None:
        raise Conflict("This property is archived")
    tenants = await repo.list_tenants(ctx.db, tenancy_id)
    if not tenants or sum(t.is_lead for t in tenants) != 1:
        raise Conflict("Add at least one tenant and choose a lead tenant before activating")
    if any(t.erased for t in tenants):
        raise Conflict("Remove erased people from the tenants before activating")
    user_ids = [t.user_id for t in tenants if t.user_id is not None]
    if set(user_ids) - await repo.agency_member_ids(ctx.db, ctx.agency_id, user_ids):
        raise Conflict("Remove people who no longer have access before activating")
    # Spec 9, D3: the tenancy this one renews ends the day before it starts (below, after the
    # invites), so it is left out of this pre-check; the database constraint still holds.
    previous = await renewals.previous_for_activation(ctx, row)
    if await repo.active_overlap_exists(
        ctx.db,
        property_id=row.property_id,
        start=row.start_date,
        end=row.end_date,
        exclude_id=tenancy_id,
        renewed_id=previous.id if previous else None,
    ):
        raise Conflict(OVERLAP_MESSAGE)

    # Before the first membership is written: the workspace lock every access change takes
    # (the invites below take it again, which is harmless), so this request never holds a
    # membership row while it waits for the lock.
    await lock_agency_members(ctx)
    invites = []
    for t in tenants:
        if t.user_id is not None or t.invite_email is None or t.invite_full_name is None:
            continue
        invites.append(
            (
                t,
                await invite_member(
                    ctx, idp, email=t.invite_email, full_name=t.invite_full_name, role_key="tenant"
                ),
            )
        )
    invited = len(invites)
    seen_users = {t.user_id for t in tenants if t.user_id is not None}
    for t, member in invites:
        if member.user_id in seen_users:
            # The invited address belongs to someone already listed: keep one row.
            await repo.delete_tenant(ctx.db, t.id)
            if t.is_lead:
                keep = next(x for x in tenants if x.user_id == member.user_id)
                await repo.set_lead(ctx.db, tenancy_id, keep.id)
        else:
            await repo.link_invite(ctx.db, t.id, member.user_id)
            seen_users.add(member.user_id)
    granted = 0
    for t in tenants:
        if t.user_id is None:
            continue
        if await access_repo.person_accepted(ctx.db, ctx.agency_id, t.user_id):
            await grant_membership(
                ctx.db,
                agency_id=ctx.agency_id,
                user_id=t.user_id,
                role_key="tenant",
                invited_by=ctx.user_id,
            )
            granted += 1
        else:
            # Listed here in another role but never accepted (spec 12, D47): they are invited
            # like a new tenant and get access when they accept.
            await invite_listed_person(ctx, idp, user_id=t.user_id, role_key="tenant")
            invited += 1

    withdrawn = previous is not None and await renewals.end_previous(ctx, row, previous)
    try:
        async with ctx.db.begin_nested():
            await repo.mark_active(ctx.db, tenancy_id, ctx.user_id)
    except IntegrityError as exc:  # pragma: no cover - the locked pre-check above wins
        if "tenancies_no_overlap" in str(exc.orig):
            raise Conflict(OVERLAP_MESSAGE) from exc
        raise
    closed = await repo.close_open_listings(ctx.db, row.property_id)
    cancelled: list[UUID] = []
    for c in closed:
        # Same transaction and agency scope: a let property leaves the marketplace at once,
        # and its open viewings are cancelled.
        await sync_marketplace_listing(ctx.db, c.id)
        cancelled += await cancel_open_viewings(
            ctx.db, agency_id=ctx.agency_id, listing_id=c.id, actor_user_id=ctx.user_id
        )
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="listing.close",
            outcome="allowed",
            target_type="listing",
            target_id=str(c.id),
            metadata={"reason": "tenancy_activated", "tenancy_id": str(tenancy_id)},
        )
    if previous is not None:
        await renewals.after_activation(ctx, tenancy_id, previous)
    await _audit(
        ctx,
        "tenancy.activate",
        tenancy_id,
        invited=invited,
        granted=granted,
        closed_listing_ids=[str(c.id) for c in closed],
    )
    return ActivationResult(
        public_keys=_public_keys(closed),
        notice_withdrawn_on=previous.id if previous is not None and withdrawn else None,
        cancelled_viewings=cancelled,
    )


async def remove_public_objects(media: MediaStore, keys: list[str]) -> None:
    """After the commit: delete public photo copies. A failure is logged, never raised."""
    for key in keys:
        try:
            await media.delete(key)
        except Exception as exc:  # noqa: BLE001 - best effort; the listing is already closed
            log.error(
                "public photo delete failed",
                extra={"fields": {"key": key, "error_type": type(exc).__name__}},
            )


async def _rent_audit(
    db: AsyncSession, row: repo.TenancyRow, actor: UUID | None, action: str, **counts: int
) -> None:
    await audit(
        db,
        agency_id=row.agency_id,
        actor_user_id=actor,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(row.id),
        metadata=dict(counts),
    )


async def _apply_last_day(
    db: AsyncSession, row: repo.TenancyRow, ended_on: date | None, actor: UUID | None
) -> None:
    """Make the rent charges match a new last day (None: no end any more), with the property and
    the tenancy locked (lock order: property, tenancy, rent account). Spec 6a, 4.1: charges due
    after it are reversed; when an earlier scheduled end moves later or goes, the charges that
    end reversed are created again."""
    if ended_on is not None:
        reversed_charges = await reverse_after_end(
            db, tenancy_id=row.id, ended_on=ended_on, actor=actor
        )
        if reversed_charges:
            await _rent_audit(
                db, row, actor, "rent.end_reversal", charges_reversed=reversed_charges
            )
    if row.ended_on is not None:  # only an earlier scheduled end can have reversed any
        restored = await restore_after_end(
            db,
            agency_id=row.agency_id,
            tenancy_id=row.id,
            frequency=row.rent_frequency,
            amount_pence=row.rent_pence,
            ended_on=ended_on,
            today=london_today(),
        )
        if restored:
            await _rent_audit(db, row, actor, "rent.end_restore", charges_restored=restored)


async def finish(
    db: AsyncSession,
    row: repo.TenancyRow,
    *,
    ended_on: date,
    end_reason: str,
    actor: UUID | None,
) -> None:
    """End an active tenancy now, with the property and the tenancy locked. `actor` is None
    when the daily job does it."""
    await repo.mark_ended(db, row.id, ended_on, end_reason)
    await _apply_last_day(db, row, ended_on, actor)
    # Spec 9, D12: tenants keep their access until the tenancy is archived
    # (app.move_out.archive removes the memberships then).
    await audit(
        db,
        agency_id=row.agency_id,
        actor_user_id=actor,
        action="tenancy.end",
        outcome="allowed",
        target_type=KIND,
        target_id=str(row.id),
        metadata={"end_reason": end_reason},
    )


async def end_for_renewal(
    db: AsyncSession, old: repo.TenancyRow, last: date, actor: UUID | None
) -> None:
    """Spec 9, D3: end the renewed tenancy on `last` with the reason `renewed`, as `end()`
    does: scheduled when `last` is after today (UK), at once otherwise. The caller holds the
    property and both tenancies, and has checked that `last` is not after any current last day
    (on that very day only the reason changes)."""
    if last <= london_today():
        await finish(db, old, ended_on=last, end_reason="renewed", actor=actor)
        return
    await repo.set_scheduled_end(db, old.id, last, "renewed")
    await _apply_last_day(db, old, last, actor)
    await audit(
        db,
        agency_id=old.agency_id,
        actor_user_id=actor,
        action="tenancy.schedule_end",
        outcome="allowed",
        target_type=KIND,
        target_id=str(old.id),
        metadata={"end_reason": "renewed", "ended_on": last.isoformat()},
    )


async def _runs_into_another(ctx: Ctx, row: repo.TenancyRow, last: date | None) -> bool:
    return await repo.active_overlap_exists(
        ctx.db, property_id=row.property_id, start=row.start_date, end=last, exclude_id=row.id
    )


async def _renewed(ctx: Ctx, row: repo.TenancyRow) -> bool:
    """Spec 9, D3: ended by a renewal, or renewed by one that is no longer a draft. Its end then
    belongs to the renewal (the reason `renewed` is never overwritten)."""
    if row.end_reason == "renewed":
        return True
    renewal = await repo.renewal_of(ctx.db, row.id)
    return renewal is not None and renewal[1] != "draft"


async def end(ctx: Ctx, tenancy_id: UUID, body: TenancyEndIn) -> None:
    """A last day after today (UK) is scheduled: the tenancy stays active until the daily job
    ends it. Today or earlier ends it now. An active tenancy's scheduled day can be changed."""
    row = await _locked(ctx, tenancy_id)
    if row.status != "active":
        raise Conflict("Only an active tenancy can be ended")
    if await _renewed(ctx, row):
        raise Conflict(RENEWED_END)
    if body.ended_on < row.start_date:
        raise BadRequest("The end date cannot be before the tenancy started")
    later = body.ended_on > london_today()
    # A scheduled end frees the days after it for a new tenancy, so a later day (even a past
    # one, before the job has run) must not reach into one.
    moved_later = row.ended_on is not None and body.ended_on > row.ended_on
    if (later or moved_later) and await _runs_into_another(ctx, row, body.ended_on):
        raise Conflict(END_OVERLAPS)
    if not later:
        await finish(
            ctx.db, row, ended_on=body.ended_on, end_reason=body.end_reason, actor=ctx.user_id
        )
        return
    if (row.ended_on, row.end_reason) == (body.ended_on, body.end_reason):
        return
    await repo.set_scheduled_end(ctx.db, tenancy_id, body.ended_on, body.end_reason)
    await _apply_last_day(ctx.db, row, body.ended_on, ctx.user_id)
    await _audit(
        ctx,
        "tenancy.schedule_end",
        tenancy_id,
        end_reason=body.end_reason,
        ended_on=body.ended_on.isoformat(),
    )


async def end_can_be_cancelled(ctx: Ctx, row: repo.TenancyRow) -> bool:
    """What `cancel_end` checks of a scheduled end: nothing starts after it on the property,
    and no renewal has taken over."""
    return not (await _runs_into_another(ctx, row, row.end_date) or await _renewed(ctx, row))


async def cancel_end(ctx: Ctx, tenancy_id: UUID) -> None:
    """Drop an active tenancy's scheduled end; the rent charges it reversed come back."""
    row = await _locked(ctx, tenancy_id)
    if row.status != "active" or row.ended_on is None:
        raise Conflict(NOT_SCHEDULED)
    # Spec 9, D3: once its renewal is active, the tenancy must end before it (otherwise rent
    # would run on both after the fixed term).
    if not await end_can_be_cancelled(ctx, row):
        raise Conflict(CANCEL_OVERLAPS)
    await repo.set_scheduled_end(ctx.db, tenancy_id, None, None)
    await _apply_last_day(ctx.db, row, None, ctx.user_id)
    await _audit(ctx, "tenancy.cancel_end", tenancy_id, ended_on=row.ended_on.isoformat())


async def _delete_cancels(ctx: Ctx, tenancy_id: UUID, agreement_status: str | None) -> bool:
    """Whether deleting this draft cancels it instead. Every agreement counts, cancelled ones
    too (a cancelled one keeps its files and history), and a completed agreement is kept."""
    return agreement_status == "completed" or await agreements_repo.any_has_files_or_events(
        ctx.db, tenancy_id
    )


async def delete_draft(ctx: Ctx, tenancy_id: UUID) -> None:
    """Remove a draft. If its agreement has any file or history, the draft is cancelled
    instead (kept, with its tenants, for the record) and the agreement is cancelled with the
    reason (spec section 2), unless it is completed: a completed agreement is kept as it is.
    Otherwise the agreement, the tenant rows and the tenancy go in one transaction."""
    row = await _locked(ctx, tenancy_id)
    if row.status != "draft":
        raise Conflict("Only a draft tenancy can be deleted")
    agreement_id = await agreements_repo.latest_for_tenancy(ctx.db, tenancy_id)
    agreement = (
        await agreements_repo.get_agreement(ctx.db, agreement_id, for_update=True)
        if agreement_id
        else None
    )
    if await _delete_cancels(ctx, tenancy_id, agreement.status if agreement else None):
        # A completed agreement stays completed (it is a signed record, kept for 6 years from
        # the cancellation); any other open agreement is cancelled with the reason.
        if agreement is not None and agreement.status not in CLOSED_STATUSES:
            await close_agreement(ctx, agreement, DRAFT_CANCEL_REASON)
        await repo.mark_cancelled(ctx.db, tenancy_id, ctx.user_id)
        await _audit(
            ctx,
            "tenancy.cancel",
            tenancy_id,
            property_id=str(row.property_id),
            agreement_id=str(agreement.id) if agreement else None,
        )
        return
    if agreement is not None:
        await agreements_repo.delete_agreement(ctx.db, agreement.id)
    await repo.delete_tenants(ctx.db, tenancy_id)
    await repo.delete_tenancy(ctx.db, tenancy_id)
    await _audit(
        ctx,
        "tenancy.delete_draft",
        tenancy_id,
        property_id=str(row.property_id),
        application_id=str(row.application_id) if row.application_id else None,
    )


def _tenant_out(ctx: Ctx, t: repo.TenantRow) -> TenancyTenantOut:
    show_email = ctx.has("tenancies.manage")
    if t.user_id is None:
        name = display_name(t.invite_full_name, erased=t.erased)
        email = display_email(t.invite_email, erased=t.erased)
    else:
        name = display_name(t.user_full_name, erased=t.erased)
        email = display_email(t.user_email, erased=t.erased)
    return TenancyTenantOut(
        id=t.id,
        user_id=t.user_id,
        full_name=name,
        email=email if show_email else None,
        is_lead=t.is_lead,
        pending_invite=t.user_id is None,
    )


async def get_tenancy_detail(ctx: Ctx, tenancy_id: UUID) -> TenancyOut:
    await require_resource(ctx, KIND, tenancy_id)
    row = await repo.get_tenancy(ctx.db, tenancy_id)
    prop = await property_repo.get_property(ctx.db, row.property_id) if row else None
    if row is None or prop is None:  # deleted concurrently
        raise NotFound(f"{KIND} not found")
    landlords = await property_repo.list_landlords(ctx.db, row.property_id)
    agreement_id = await agreements_repo.latest_for_tenancy(ctx.db, tenancy_id)
    agreement = await agreements_repo.get_agreement(ctx.db, agreement_id) if agreement_id else None
    return TenancyOut(
        id=row.id,
        property_id=row.property_id,
        property_address=one_line_address(
            prop.address_line1, prop.address_line2, prop.town, prop.postcode
        ),
        property_type=prop.property_type,
        jurisdiction=prop.jurisdiction,
        application_id=row.application_id,
        status=row.status,
        start_date=row.start_date,
        end_date=row.end_date,
        rent_pence=row.rent_pence,
        rent_frequency=row.rent_frequency,
        notice_period_days=row.notice_period_days,
        ended_on=row.ended_on,
        end_reason=row.end_reason,
        tenants=[_tenant_out(ctx, t) for t in await repo.list_tenants(ctx.db, tenancy_id)],
        landlord_names=[display_name(lo.full_name, erased=lo.erased) for lo in landlords],
        agency_name=ctx.agency_name,
        can_manage=ctx.has("tenancies.manage"),
        agreement_status=agreement.status if agreement else None,
        cancelled_at=row.cancelled_at,
        delete_cancels=row.status == "draft"
        and await _delete_cancels(ctx, tenancy_id, agreement.status if agreement else None),
        **await _renewal_fields(ctx, row),
    )


def renewal_state(row: repo.TenancyRow, renewal: tuple[UUID, str] | None, today: date) -> str:
    """Spec 9, D8: read from the records, never stored."""
    if row.end_reason == "renewed":
        return "renewed"
    if row.status == "ended":
        return "ended"
    if renewal is not None:
        return "in_progress" if renewal[1] == "draft" else "renewed"
    if row.ended_on is not None:
        return "ending"
    if row.end_date is None:
        return "not_fixed_term"
    return "continuing" if row.end_date < today else "none"


async def _renewal_fields(ctx: Ctx, row: repo.TenancyRow) -> dict[str, object]:
    renewal = await repo.renewal_of(ctx.db, row.id)
    shown = renewal
    if renewal is not None and ctx.role_key == "tenant":
        # A tenant who is not on the renewal is not told about it (its id or its state).
        on_it = {t.user_id for t in await repo.list_tenants(ctx.db, renewal[0])}
        shown = renewal if ctx.user_id in on_it else None
    return {
        "renews_tenancy_id": row.renews_tenancy_id,
        "renewal_tenancy_id": shown[0] if shown else None,
        "renewal_state": renewal_state(row, shown, london_today()),
        "archived_at": row.archived_at,
        "can_archive": ctx.has("move_out.manage")
        and row.status == "ended"
        and row.archived_at is None,
        "can_renew": ctx.has("tenancies.manage")
        and row.status == "active"
        and row.archived_at is None
        and renewal is None
        and row.end_reason != "renewed"
        and row.end_date is not None,  # spec 9, D25: a periodic tenancy has no term to renew
    }


def _cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    ts, id_ = decode_cursor(cursor)
    try:
        return ts, UUID(id_)
    except ValueError as exc:
        raise BadRequest("invalid cursor") from exc


async def list_tenancies(
    ctx: Ctx,
    *,
    property_id: UUID | None,
    status: str | None,
    limit: int,
    cursor: str | None,
    archived: bool | None = None,
) -> Page[TenancyListItem]:
    rows = await repo.list_tenancies(
        ctx.db,
        visible=visible_ids(ctx, KIND),
        property_id=property_id,
        status=status,
        limit=limit + 1,
        after=_cursor(cursor),
        archived=archived,
    )
    more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    agreement_statuses = await agreements_repo.statuses_for_tenancies(ctx.db, [r.id for r in rows])
    items = [
        TenancyListItem(
            id=r.id,
            property_id=r.property_id,
            property_address=r.property_address,
            status=r.status,
            start_date=r.start_date,
            end_date=r.end_date,
            rent_pence=r.rent_pence,
            rent_frequency=r.rent_frequency,
            lead_tenant_name=r.lead_tenant_name,
            agreement_status=agreement_statuses.get(r.id),
            ended_on=r.ended_on,
            archived=r.archived,
        )
        for r in rows
    ]
    return Page[TenancyListItem](items=items, next_cursor=next_cursor)
