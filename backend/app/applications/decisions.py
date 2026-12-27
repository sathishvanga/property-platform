"""Approve and reject (spec 5.2). Both lock the property, then the application, and change the
status with a conditional update, so of two concurrent decisions exactly one wins."""

from uuid import UUID

from sqlalchemy import func, update

from app.access.service import audit
from app.applications import repository as repo
from app.applications.models import OPEN_APPLICATION_STATUSES, Application
from app.applications.service import KIND, decide_allowed, get_visible, missing_checks
from app.auth.deps import Ctx
from app.core.errors import Conflict, Forbidden
from app.listings.models import Listing
from app.marketplace.sync import sync_marketplace_listing
from app.properties import repository as property_repo
from app.properties.service import get_property_for_update
from app.tenancies.service import TenantSpec, create_draft_tenancy
from app.viewings.cascade import cancel_open_viewings

DEFAULT_NOTICE_PERIOD_DAYS = 30


async def _decide_guard(ctx: Ctx, application_id: UUID, action: str) -> repo.ApplicationRow:
    """Resolver check, property lock, decide rule (denials audited), application lock."""
    row = await get_visible(ctx, application_id)
    prop = await get_property_for_update(ctx, row.property_id)
    is_landlord = await property_repo.is_landlord_of(ctx.db, row.property_id, ctx.user_id)
    if not decide_allowed(ctx, approval_authority=prop.approval_authority, is_landlord=is_landlord):
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action=action,
            outcome="denied",
            target_type=KIND,
            target_id=str(application_id),
            metadata={"reason": "approval_authority"},
        )
        await ctx.db.commit()
        raise Forbidden(
            "Applications for this property are decided by the "
            + ("landlord" if prop.approval_authority == "landlord" else "agency")
        )
    locked = await repo.get_application(ctx.db, application_id, for_update=True)
    if locked is None or locked.status not in OPEN_APPLICATION_STATUSES:
        raise Conflict("This application has already been decided or withdrawn")
    return locked


async def _set_decision(ctx: Ctx, application_id: UUID, status: str, reason: str | None) -> None:
    stmt = (
        update(Application)
        .where(Application.id == application_id, Application.status.in_(OPEN_APPLICATION_STATUSES))
        .values(
            status=status,
            decided_by=ctx.user_id,
            decided_at=func.now(),
            decision_reason=reason,
            updated_at=func.now(),
        )
        .returning(Application.id)
    )
    if (await ctx.db.execute(stmt)).first() is None:  # pragma: no cover - row is locked
        raise Conflict("This application has already been decided or withdrawn")


def _check_refusal(ctx: Ctx, check: repo.CheckRow) -> str:
    """Names the check in the way and who can deal with it; never whose check it is."""
    if check.status == "failed":
        return f"{check.name} was recorded as failed, so this application cannot be approved."
    if ctx.has("applications.review"):
        return f"{check.name} has not been recorded yet. Record it first."
    return f"{check.name} has not been recorded yet. The agency must record it first."


async def approve(ctx: Ctx, application_id: UUID) -> tuple[UUID, list[UUID]]:
    """Approve: required checks done, draft tenancy for the lead and every joint applicant,
    listing stops accepting applications and the open viewings of it are cancelled, except the
    lead's and joint applicants' own.
    Returns the new tenancy id and the viewings cancelled."""
    row = await _decide_guard(ctx, application_id, "application.approve")
    checks = await repo.list_checks(ctx.db, application_id)
    outstanding = missing_checks(row, checks)
    if outstanding:
        raise Conflict(_check_refusal(ctx, outstanding[0]))
    if await repo.applicant_membership_status(ctx.db, ctx.agency_id, row.lead_user_id) != "active":
        raise Conflict("The lead applicant no longer has access")
    people = await repo.list_people(ctx.db, application_id)
    tenants = [
        TenantSpec(user_id=p.user_id, full_name=None, email=None, is_lead=p.kind == "lead")
        if p.user_id is not None
        else TenantSpec(user_id=None, full_name=p.full_name, email=p.email, is_lead=False)
        for p in people
        if p.kind in ("lead", "joint_applicant")
    ]
    await _set_decision(ctx, application_id, "approved", None)
    tenancy_id = await create_draft_tenancy(
        ctx,
        property_id=row.property_id,
        start_date=row.move_in_date,
        end_date=None,
        rent_pence=row.listing_rent_pence,
        rent_frequency=row.listing_rent_frequency,
        notice_period_days=DEFAULT_NOTICE_PERIOD_DAYS,
        tenants=tenants,
        application_id=application_id,
    )
    await ctx.db.execute(
        update(Listing)
        .where(Listing.id == row.listing_id)
        .values(accepting_applications=False, updated_at=func.now())
    )
    await sync_marketplace_listing(ctx.db, row.listing_id)
    cancelled = await cancel_open_viewings(
        ctx.db,
        agency_id=ctx.agency_id,
        listing_id=row.listing_id,
        actor_user_id=ctx.user_id,
        reason="no_longer_available",
        keep_requesters={
            row.lead_user_id,
            *(
                p.user_id
                for p in people
                if p.kind in ("lead", "joint_applicant") and p.user_id is not None
            ),
        },
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="application.approve",
        outcome="allowed",
        target_type=KIND,
        target_id=str(application_id),
        metadata={"tenancy_id": str(tenancy_id)},
    )
    return tenancy_id, cancelled


async def reject(ctx: Ctx, application_id: UUID, reason: str) -> None:
    row = await _decide_guard(ctx, application_id, "application.reject")
    await _set_decision(ctx, application_id, "rejected", reason)
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="application.reject",
        outcome="allowed",
        target_type=KIND,
        target_id=str(application_id),
        metadata={"previous_status": row.status},
    )
