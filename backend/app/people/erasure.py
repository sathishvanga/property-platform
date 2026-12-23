"""Personal-data erasure (spec 5.5) and the shared application blanking used by retention.

Field list blanked by `erase_person`:
Confirmation: the exact current name, or the email (case-insensitive) when the name is blank.
- users: full_name -> '', phone -> NULL, email -> 'erased+<id>@invalid', last_login_at ->
  NULL (when they last signed in is about them too), erased_at set.
- application_people rows of the person (by user id or matching email): full_name -> '',
  email, employment_status, annual_income_pence -> NULL.
- applications they lead, via `blank_application_personal_data` (all statuses, including
  withdrawn): every person row as above, message and pets_detail -> NULL, decision_reason ->
  '' (rejected) or NULL, check notes -> NULL, erased_at set.
- viewings they requested (all ended: an open one blocks erasure): message and staff_note ->
  NULL, erased_at set. Status, times and outcome stay, so applications still show the viewing.
- tenancy invite rows with their email (only drafts have invite rows): invite_full_name and
  invite_email -> ''. The draft then shows "Erased person" and cannot be activated until the
  row is replaced.
- move-out records of their tenancies: forwarding address -> '' (spec 9, D21).
- memberships in this agency: removed, and the name and email the workspace typed for an
  invite (invite_full_name, invite_email) -> ''.
- memberships in other workspaces that the person never accepted: removed (spec 12, D60).
  They do not block the erasure; access elsewhere that the person accepted does.
Who can be erased (spec 12, D48): only a person who has accepted an invite to this workspace
or came to it by their own act (an application, a viewing request). Never a platform operator.
Agreements are not touched (agreements spec section 8): signer records and every stored file
stay until the agreement's retention ends, and the person page says until when. A person who is
signing an agreement still in progress cannot be erased.
Messages (messages spec 10.2): their in-app entries, read states and notification preferences
are deleted; messages they sent and subjects they wrote stay until the conversation's retention
ends (shown as "Erased person"), and the person page says until when. Delivery rows keep only
the user id, type and status and are not changed.
After the commit the identity-provider user is disabled (retried); a final failure is audited
as `person.erase.idp_disable` (denied) for `python -m app.cli retry-erasure-disable <user_id>`.
"""

import asyncio
import logging
from datetime import date
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.access import repository as access_repo
from app.access.models import Membership, User
from app.access.service import audit
from app.agreements.retention import kept_until
from app.applications.models import Application, ApplicationCheck, ApplicationPerson
from app.auth.deps import Ctx
from app.auth.idp import IdentityProvider
from app.cases.retention import years_after
from app.core.config import Settings
from app.core.db import set_db_scope
from app.core.errors import BadRequest, Conflict, NotFound
from app.inspections.models import CLOSED_STATUSES
from app.messages.models import ConversationRead
from app.messages.retention import conversation_kept_until
from app.move_out.service import blank_forwarding_for_person
from app.notifications.models import Notification, NotificationPreference
from app.people import repository as repo
from app.tenancies.models import TenancyTenant
from app.viewings.models import Viewing

log = logging.getLogger(__name__)

# One attempt plus three retries.
RETRY_DELAYS_SECONDS: tuple[float, ...] = (0.5, 1.0, 2.0)

# Refusal reasons in words, for the 409 detail shown to the admin.
BLOCKER_TEXT = {
    "active_tenancy": "they have an active tenancy",
    "open_application": "they have an open application",
    "open_viewing": "they have an open viewing",
    "open_agreement": "they are signing a tenancy agreement that is still in progress",
    "other_agency": "they have access to another agency",
    "staff_member": "they are a member of agency staff",
    "already_erased": "their personal data has already been erased",
    "owns_workspace_properties": (
        "they own this workspace and it has properties (archive or hand over the properties "
        "first)"
    ),
    "open_complaint": "they have an open complaint",
    "platform_operator": "they are a platform operator",
}
# Spec 12, D48: a workspace erases only people who came to it. The same words whether or not
# the email has an account, so the refusal says nothing about the person.
NEVER_ACCEPTED_MESSAGE = (
    "This person has not accepted an invite to this workspace, so their data cannot be "
    "erased here. You can remove their access instead."
)


async def blank_application_personal_data(db: AsyncSession, *, application_ids: list[UUID]) -> None:
    """Blank the personal fields of these applications and all their people. Needs the agency
    scope. Ids, statuses and dates stay so the history (and audit trail) still makes sense."""
    if not application_ids:
        return
    people = select(ApplicationPerson.id).where(
        ApplicationPerson.application_id.in_(application_ids)
    )
    await db.execute(
        update(ApplicationPerson)
        .where(ApplicationPerson.application_id.in_(application_ids))
        .values(
            full_name="",
            email=None,
            employment_status=None,
            annual_income_pence=None,
            updated_at=func.now(),
        )
    )
    await db.execute(
        update(ApplicationCheck)
        .where(ApplicationCheck.application_person_id.in_(people))
        .values(note=None)
    )
    await db.execute(
        update(Application)
        # Keep the date of an earlier blanking (retention purge or erasure): history only.
        .where(Application.id.in_(application_ids), Application.erased_at.is_(None))
        .values(
            message=None,
            pets_detail=None,
            decision_reason=case((Application.status == "rejected", ""), else_=None),
            erased_at=func.now(),
            updated_at=func.now(),
        )
    )


async def blank_viewing_personal_data(db: AsyncSession, *where: Any) -> list[UUID]:
    """Blank the requester's message and the internal note of the matching viewings, keeping
    the date of an earlier blanking. Needs the agency scope. Returns the ids blanked now."""
    rows = await db.execute(
        update(Viewing)
        .where(*where, Viewing.erased_at.is_(None))
        .values(message=None, staff_note=None, erased_at=func.now(), updated_at=func.now())
        .returning(Viewing.id)
    )
    return [r[0] for r in rows]


ConfirmWith = Literal["full_name", "email"]


def erase_confirm_with(user: repo.UserRecord) -> ConfirmWith:
    """What the admin types to confirm: the name, or the email when the account has no name
    (self sign-up collects none until the person applies)."""
    return "full_name" if user.full_name.strip() else "email"


def confirm_matches(user: repo.UserRecord, typed: str) -> bool:
    """Exact current name, or the email (case-insensitive, trimmed) when the name is blank.
    Empty input never matches."""
    value = typed.strip()
    if not value:
        return False
    if erase_confirm_with(user) == "full_name":
        return value == user.full_name
    return value.lower() == user.email.strip().lower()


async def erase_blockers(ctx: Ctx, user: repo.UserRecord) -> list[str]:
    if user.erased_at is not None:
        return ["already_erased"]
    blockers = []
    if await repo.has_active_tenancy(ctx.db, user.id):
        blockers.append("active_tenancy")
    if await repo.has_open_application(ctx.db, user.id, user.email):
        blockers.append("open_application")
    if await repo.has_open_viewing(ctx.db, user.id):
        blockers.append("open_viewing")
    if await repo.has_open_agreement(ctx.db, user.id):
        blockers.append("open_agreement")
    if await repo.has_other_agency_membership(ctx.db, user.id):
        blockers.append("other_agency")
    if await repo.is_staff_member(ctx.db, ctx.agency_id, user.id):
        blockers.append("staff_member")
    if await repo.owns_workspace_with_properties(ctx.db, ctx.agency_id, user_id=user.id):
        blockers.append("owns_workspace_properties")
    if await repo.has_open_complaint(ctx.db, user.id):
        blockers.append("open_complaint")
    if await repo.is_platform_operator(ctx.db, user.id):
        # Spec 12, D48: erasure disables the sign-in, and nobody's workspace may take a
        # platform operator's account away.
        blockers.append("platform_operator")
    return blockers


async def erase_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
    """Why some of the person's data stays after erasure, in plain words (agreements spec
    section 8, messages spec 10.2, issues and complaints spec 10.2, inspections spec 10.2,
    rent spec section 7)."""
    parts = [
        p
        for p in (
            await _agreement_notice(db, user_id, settings),
            await _message_notice(db, user_id, settings),
            await _case_notice(db, user_id, settings),
            await _inspection_notice(db, user_id, settings),
            await _rent_notice(db, user_id, settings),
        )
        if p
    ]
    return ". ".join(parts) or None


def _day(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


async def _message_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
    dates = []
    for k in await repo.kept_conversations(db, user_id):
        until = conversation_kept_until(
            kind=k.kind,
            tenancy_status=k.tenancy_status,
            ended_on=k.ended_on,
            cancelled_at=k.cancelled_at,
            last_message_at=k.last_message_at,
            years=settings.message_retention_years,
            cancelled_days=settings.cancelled_agreement_retention_days,
        )
        if until is None:
            return (
                "Messages they sent are kept until "
                f"{settings.message_retention_years} years after the tenancy ends, then removed"
            )
        dates.append(until)
    if not dates:
        return None
    return f"Messages they sent are kept until {_day(max(dates))}, then removed"


def case_kept_until(kept: repo.KeptCase, settings: Settings) -> date | None:
    """The last day an issue or complaint is kept (spec 8a 10.3), or None while it can still
    change: an issue on a tenancy that has not ended or an unresolved property-level issue."""
    if kept.kind == "complaint":
        if kept.closed_at is None:
            return None
        return years_after(kept.closed_at.date(), settings.complaint_retention_years)
    years = settings.issue_retention_years
    if kept.tenancy_status is None:
        if kept.status != "resolved":
            return None
        return years_after(kept.last_activity_at.date(), years)
    if kept.tenancy_status != "ended" or kept.ended_on is None:
        return None
    return years_after(max(kept.ended_on, kept.last_activity_at.date()), years)


def case_pending_notice(kept: repo.KeptCase, settings: Settings) -> str:
    """The notice for a case with no end date yet, naming what it waits for."""
    if kept.kind == "complaint":
        years, event = settings.complaint_retention_years, "the complaint is closed"
    elif kept.tenancy_status is None:
        years, event = settings.issue_retention_years, "the issue is resolved"
    else:
        years, event = settings.issue_retention_years, "the tenancy ends"
    return (
        f"Issues and complaints they reported are kept until {years} years after {event}, "
        "then removed"
    )


async def _case_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
    dates = []
    for kept in await repo.kept_cases(db, user_id):
        until = case_kept_until(kept, settings)
        if until is None:
            return case_pending_notice(kept, settings)
        dates.append(until)
    if not dates:
        return None
    return f"Issues and complaints they reported are kept until {_day(max(dates))}, then removed"


def inspection_kept_until(kept: repo.KeptInspection, settings: Settings) -> date | None:
    """The last day an inspection is kept (spec 8b 10.3), or None while it can still change:
    on a tenancy that has not ended, or requested or scheduled."""
    years = settings.inspection_retention_years
    if kept.status not in CLOSED_STATUSES:
        return None
    if kept.tenancy_status is None:
        return years_after(kept.last_activity_at.date(), years)
    if kept.tenancy_status != "ended" or kept.ended_on is None:
        return None
    return years_after(max(kept.ended_on, kept.last_activity_at.date()), years)


async def _inspection_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
    dates = []
    for kept in await repo.kept_inspections(db, user_id):
        until = inspection_kept_until(kept, settings)
        if until is None:
            event = "the tenancy ends" if kept.tenancy_status else "the inspection is closed"
            return (
                "Inspection replies and comments they wrote are kept until "
                f"{settings.inspection_retention_years} years after {event}, then removed"
            )
        dates.append(until)
    if not dates:
        return None
    return (
        f"Inspection replies and comments they wrote are kept until {_day(max(dates))}, "
        "then removed"
    )


def rent_kept_until(kept: repo.KeptRent, settings: Settings) -> date | None:
    """The last day a tenancy's rent records keep their references and notes (spec 6a,
    section 7), or None while the tenancy has not ended."""
    if kept.tenancy_status != "ended" or kept.ended_on is None:
        return None
    last = kept.last_entry_at.date() if kept.last_entry_at else kept.ended_on
    return years_after(max(kept.ended_on, last), settings.rent_retention_years)


async def _rent_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
    dates = []
    for kept in await repo.kept_rent(db, user_id):
        until = rent_kept_until(kept, settings)
        if until is None:
            return (
                "Rent records of their tenancy are kept until "
                f"{settings.rent_retention_years} years after the tenancy ends, then their "
                "references and notes are removed"
            )
        dates.append(until)
    if not dates:
        return None
    return (
        f"Rent records of their tenancy are kept until {_day(max(dates))}, then their "
        "references and notes are removed"
    )


async def _agreement_notice(db: AsyncSession, user_id: UUID, settings: Settings) -> str | None:
    dates = []
    for k in await repo.kept_agreements(db, user_id):
        until = kept_until(
            status=k.status,
            tenancy_status=k.tenancy_status,
            ended_on=k.ended_on,
            cancelled_at=k.cancelled_at,
            tenancy_cancelled_at=k.tenancy_cancelled_at,
            years=settings.agreement_retention_years,
            cancelled_days=settings.cancelled_agreement_retention_days,
        )
        if until is None:
            return (
                "A signed agreement must be kept until "
                f"{settings.agreement_retention_years} years after the tenancy ends"
            )
        dates.append(until)
    if not dates:
        return None
    return f"A signed agreement must be kept until {_day(max(dates))}"


async def disable_identity(idp: IdentityProvider, sub: str) -> bool:
    """Disable the identity-provider user: one attempt plus retries. True on success."""
    if sub.startswith(access_repo.UNLINKED_SUB_PREFIX):
        return True  # added without an invite and never invited: the provider holds nothing
    for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
        try:
            await idp.disable_user(sub)
            return True
        except Exception as exc:  # the erasure is already committed; never let this escape
            log.warning(
                "identity provider disable failed",
                extra={"fields": {"attempt": attempt + 1, "error_type": type(exc).__name__}},
            )
            if attempt < len(RETRY_DELAYS_SECONDS):
                await asyncio.sleep(RETRY_DELAYS_SECONDS[attempt])
    return False


async def erase_person(
    ctx: Ctx, idp: IdentityProvider, *, user_id: UUID, confirm_name: str
) -> None:
    """Erase in one transaction (committed here), then disable the identity-provider user.
    On return the session is scoped to the caller's agency again, ready for reads."""
    if not await repo.is_known_to_agency(ctx.db, ctx.agency_id, user_id):
        raise NotFound("person not found")
    if not await access_repo.person_accepted(ctx.db, ctx.agency_id, user_id):
        # Checked before anything about the account is read: a row that was never accepted
        # can be removed, not erased (spec 12, D48).
        raise Conflict(NEVER_ACCEPTED_MESSAGE)
    user = await repo.get_user_record(ctx.db, user_id, for_update=True)
    if user is None:  # pragma: no cover - known to the agency implies the row exists
        raise NotFound("person not found")
    blockers = await erase_blockers(ctx, user)
    if blockers:
        reasons = "; ".join(BLOCKER_TEXT[b] for b in blockers)
        raise Conflict(f"This person's data can't be erased: {reasons}")
    if not confirm_matches(user, confirm_name):
        if erase_confirm_with(user) == "email":
            raise BadRequest("The email you typed does not match this person's email address")
        raise BadRequest("The name you typed does not match this person's current name")

    email = user.email.lower()
    led = await repo.led_application_ids(ctx.db, user_id)
    await blank_application_personal_data(ctx.db, application_ids=led)
    own_rows = (
        await ctx.db.execute(
            update(ApplicationPerson)
            .where(
                (ApplicationPerson.user_id == user_id)
                | (func.lower(ApplicationPerson.email) == email)
            )
            .values(
                full_name="",
                email=None,
                employment_status=None,
                annual_income_pence=None,
                updated_at=func.now(),
            )
            .returning(ApplicationPerson.id)
        )
    ).all()
    await ctx.db.execute(
        update(ApplicationCheck)
        .where(ApplicationCheck.application_person_id.in_([r[0] for r in own_rows]))
        .values(note=None)
    )
    viewings = await blank_viewing_personal_data(ctx.db, Viewing.requester_user_id == user_id)
    # Spec 9, D21: a forwarding address given for a tenancy of the person goes now.
    await blank_forwarding_for_person(ctx, user_id)
    invites = (
        await ctx.db.execute(
            update(TenancyTenant)
            .where(TenancyTenant.user_id.is_(None), TenancyTenant.invite_email == email)
            .values(invite_full_name="", invite_email="")
            .returning(TenancyTenant.id)
        )
    ).all()
    entries = (
        await ctx.db.execute(
            delete(Notification)
            .where(Notification.recipient_user_id == user_id)
            .returning(Notification.id)
        )
    ).all()
    await ctx.db.execute(delete(ConversationRead).where(ConversationRead.user_id == user_id))
    await ctx.db.execute(
        delete(NotificationPreference).where(NotificationPreference.user_id == user_id)
    )
    removed = (
        await ctx.db.execute(
            update(Membership)
            .where(
                Membership.agency_id == ctx.agency_id,
                Membership.user_id == user_id,
                Membership.status != "removed",
            )
            .values(status="removed", updated_at=func.now())
            .returning(Membership.id)
        )
    ).all()
    # What the workspace typed when it invited them to a role they never took up.
    await ctx.db.execute(
        update(Membership)
        .where(Membership.agency_id == ctx.agency_id, Membership.user_id == user_id)
        .values(invite_full_name="", invite_email="")
    )
    await ctx.db.execute(
        update(User)
        .where(User.id == user_id)
        .values(
            full_name="",
            phone=None,
            email=f"erased+{user_id}@invalid",
            last_login_at=None,
            erased_at=func.now(),
            updated_at=func.now(),
        )
    )
    # Rows other workspaces made for this person without their accepting (spec 12, D60): they
    # did not block the erasure and they go with it. Then the blocker is read once more: an
    # invite elsewhere that was accepted while this request ran is real access after all, and
    # nothing has been committed yet.
    await repo.remove_unaccepted_elsewhere(ctx.db, user_id)
    if await repo.has_other_agency_membership(ctx.db, user_id):
        raise Conflict(f"This person's data can't be erased: {BLOCKER_TEXT['other_agency']}")
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="person.erase",
        outcome="allowed",
        target_type="person",
        target_id=str(user_id),
        metadata={
            "applications_erased": len(led),
            "viewings_erased": len(viewings),
            "invites_erased": len(invites),
            "memberships_removed": len(removed),
            "agreements_kept": len(await repo.kept_agreements(ctx.db, user_id)),
            "notifications_deleted": len(entries),
            "messages_kept": sum(
                k.messages for k in await repo.kept_conversations(ctx.db, user_id)
            ),
        },
    )
    await ctx.db.commit()

    if not await disable_identity(idp, user.cognito_sub):
        log.error(
            "erased person's sign-in could not be disabled",
            extra={"fields": {"user_id": str(user_id)}},
        )
        await set_db_scope(ctx.db, agency_id=ctx.agency_id, user_id=ctx.user_id)
        await audit(
            ctx.db,
            agency_id=ctx.agency_id,
            actor_user_id=ctx.user_id,
            action="person.erase.idp_disable",
            outcome="denied",
            target_type="person",
            target_id=str(user_id),
            metadata={"retry": "python -m app.cli retry-erasure-disable"},
        )
        await ctx.db.commit()
    await set_db_scope(ctx.db, agency_id=ctx.agency_id, user_id=ctx.user_id)


class RetryRefused(Exception):
    """The retry cannot run: unknown or not-erased person, or the provider still fails."""


async def retry_erasure_disable(db: AsyncSession, idp: IdentityProvider, user_id: UUID) -> None:
    """Operator retry of the post-erasure disable. Audited with no agency (it is global)."""
    user = await repo.get_user_record(db, user_id)
    if user is None:
        raise RetryRefused("no such user")
    if user.erased_at is None:
        raise RetryRefused("this person has not been erased; nothing to retry")
    if not await disable_identity(idp, user.cognito_sub):
        raise RetryRefused("the identity provider still refuses; try again later")
    await audit(
        db,
        agency_id=None,
        actor_user_id=None,
        action="person.erase.idp_disable",
        outcome="allowed",
        target_type="person",
        target_id=str(user_id),
    )
