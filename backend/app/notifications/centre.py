"""The notification centre, preferences and the caller's own delivery status (spec 7a,
sections 7 and 8). Every read and write is the caller's own rows in the active workspace,
except preferences, which are per person (spec D10)."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.access.service import audit
from app.agreements.models import Agreement
from app.applications.models import Application
from app.auth.deps import Ctx
from app.cases.counters import format_reference
from app.complaints.models import Complaint
from app.core.errors import NotFound
from app.core.pagination import Page, decode_id_cursor, encode_cursor
from app.inspections.models import Inspection
from app.issues.models import Issue
from app.listings.models import Listing
from app.messages.models import Conversation
from app.notifications.models import (
    CATEGORIES,
    Notification,
    NotificationLog,
    NotificationPreference,
)
from app.notifications.schemas import (
    DeliveryOut,
    NotificationOut,
    NotificationSummaryOut,
    PreferenceOut,
    PreferencesIn,
    PreferencesOut,
)
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.rent.models import RentAccount
from app.tenancies.models import Tenancy
from app.viewings.models import Viewing
from app.viewings.rules import invalid

DELIVERY_DAYS = 90
UNKNOWN_CATEGORY = "Unknown notification category"
GONE_TITLE = "This item is no longer available"
TITLES = {
    "agreement.approval_needed": "An agreement for {address} needs your approval",
    "agreement.released": "Your agreement for {address} is ready to sign",
    "agreement.signed_received": "Signed copies for {address} are ready to review",
    "agreement.correction_requested": "Your signed copy for {address} needs a correction",
    "agreement.completed": "The agreement for {address} is complete",
    "message.received": "New message about {address}",
    # Spec 8a, 9.2: the reference and the address only, never a title or a person.
    "issue.reported": "New issue {reference} at {address}",
    "issue.status_changed": "The status of issue {reference} at {address} has changed",
    "issue.updated": "New update on issue {reference} at {address}",
    "issue.assigned": "Issue {reference} at {address} has been assigned to you",
    "complaint.submitted": "New complaint {reference} about {address}",
    "complaint.updated": "There is an update on your complaint {reference}",
    "complaint.comment": "The tenant has added to complaint {reference}",
    "complaint.assigned": "Complaint {reference} has been assigned to you",
    "complaint.internal_note": "New internal note on complaint {reference}",
    "complaint.closed": "Complaint {reference} has been closed",
    # Spec 8b, 9.2: the reference and the address only; "proposed", never a right of entry.
    "inspection.requested": "An inspection of {address} has been requested ({reference})",
    "inspection.proposed": "An inspection visit to {address} has been proposed ({reference})",
    "inspection.rescheduled": (
        "The proposed inspection visit to {address} has changed ({reference})"
    ),
    "inspection.cancelled": "The inspection of {address} has been cancelled ({reference})",
    "inspection.reply": "The tenant has replied about inspection {reference} at {address}",
    "inspection.missed": "Inspection {reference} at {address} did not go ahead",
    "inspection.report_published": "A new inspection report for {address} is ready ({reference})",
    "inspection.report_shared": (
        "An inspection report for {address} has been shared with you ({reference})"
    ),
    "inspection.comment": "New comment on inspection {reference} at {address}",
    "inspection.acknowledged": (
        "An inspection report for {address} has been acknowledged ({reference})"
    ),
    # Spec 6b, section 5: fixed wording, the address only, never an amount or a date.
    "rent.due_soon": "Rent is due soon for {address}",
    "rent.unpaid": "We have not recorded a rent payment for {address}",
    "rent.arrears": "Rent for {address} is due and not recorded as received",
    # Spec 9, section 7: the address only, never a date, an amount or a person.
    "tenancy.renewal_due": "The fixed term of the tenancy at {address} ends soon",
    "tenancy.renewal_due_tenant": "Your fixed term at {address} ends soon",
    "tenancy.notice_recorded": "A notice to end the tenancy at {address} has been recorded",
    "tenancy.notice_withdrawn": "A notice to end the tenancy at {address} has been withdrawn",
    "tenancy.last_day_changed": "The last day of the tenancy at {address} has changed",
    "tenancy.started": "Your tenancy at {address} is active",
    "tenancy.deposit_returned": "The deposit for {address} is recorded as returned",
    # Applications and viewings: a place only, never a person, a reason or a time.
    "application.received": "New application for {address}",
    "application.ready": "An application for {address} is ready for your decision",
    "application.approved": "Your application for {address} has been approved",
    "application.unsuccessful": "Your application for {address} was not successful",
    "viewing.requested": "New viewing request for {address}",
    "viewing.scheduled": "A time has been set for your viewing of {address}",
    "viewing.cancelled": "Your viewing of {address} has been cancelled",
}
DOCUMENTS_LINK = "/tenancies/{id}?section=documents"
MY_AGREEMENTS_LINK = "/agreements"
MOVE_OUT_LINK = "/tenancies/{id}?section=move-out"
MY_TENANCY_LINK = "/tenancy"
MY_MOVE_OUT_LINK = "/tenancy?section=move-out"
RENT_LINK = "/tenancies/{id}/rent"
# Where each case target opens in the app.
CASE_LINKS = {
    "issue": "/issues/{id}",
    "complaint": "/complaints/{id}",
    "inspection": "/inspections/{id}",
}

# By type, not by target: an applicant and the managing side open different pages.
LETTINGS_LINKS = {
    "application.received": "/applications/{id}",
    "application.ready": "/applications/{id}",
    "application.approved": "/my-applications/{id}",
    "application.unsuccessful": "/my-applications/{id}",
    "viewing.requested": "/viewings/{id}",
    "viewing.scheduled": "/my-viewings",
    "viewing.cancelled": "/my-viewings",
}


def lettings_title(type_: str, *, address: str, area: str) -> str:
    """Applicants are given the listing's area, never the address: an unsuccessful one, or
    one whose viewing was cancelled, must not learn it from a title."""
    to_applicant = LETTINGS_LINKS[type_].startswith("/my-")
    return TITLES[type_].format(address=area if to_applicant else address)


def tenancy_link(type_: str, tenancy_id: UUID, *, tenant: bool) -> str:
    """Renewals, notices, a changed last day and the move-out open that section of the tenancy:
    on the tenant's own page, or on the page of the managing side and landlords."""
    if type_ == "tenancy.started":  # tenants only
        return MY_TENANCY_LINK
    return MY_MOVE_OUT_LINK if tenant else MOVE_OUT_LINK.format(id=tenancy_id)


def _now() -> datetime:
    return datetime.now(UTC)


async def _targets(ctx: Ctx, rows: list[Notification]) -> dict[UUID, tuple[str, str | None]]:
    """For each target: (property address, and by target type the conversation
    subject, case reference, listing area or agreement's tenancy id, or None).
    Rows go through row-level security, so a target outside the workspace is never named."""
    ids: dict[str, set[UUID]] = defaultdict(set)
    for r in rows:
        ids[r.target_type].add(r.target_id)
    found: dict[UUID, tuple[str, str | None]] = {}
    if ids["agreement"]:
        agreements = await ctx.db.execute(
            select(Agreement.id, property_address_expr(), Agreement.tenancy_id)
            .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
            .join(Property, Property.id == Tenancy.property_id)
            .where(Agreement.id.in_(ids["agreement"]))
        )
        found.update({a_id: (address, str(t_id)) for a_id, address, t_id in agreements})
    if ids["conversation"]:
        conversations = await ctx.db.execute(
            select(Conversation.id, property_address_expr(), Conversation.subject)
            .join(Property, Property.id == Conversation.property_id)
            .where(Conversation.id.in_(ids["conversation"]))
        )
        found.update({c_id: (address, subject) for c_id, address, subject in conversations})
    # A purged case shows the "gone" title (spec 8b, 10.3; the 8a review follow-up).
    for kind, model in (("issue", Issue), ("complaint", Complaint), ("inspection", Inspection)):
        if ids[kind]:
            cases = await ctx.db.execute(
                select(model.id, property_address_expr(), model.reference_no)
                .join(Property, Property.id == model.property_id)
                .where(model.id.in_(ids[kind]), model.purged_at.is_(None))
            )
            found.update({c_id: (address, format_reference(kind, n)) for c_id, address, n in cases})
    if ids["rent"]:  # the tenancy's rent; a purged rent record shows the "gone" title
        rents = await ctx.db.execute(
            select(Tenancy.id, property_address_expr())
            .join(Property, Property.id == Tenancy.property_id)
            .join(RentAccount, RentAccount.tenancy_id == Tenancy.id)
            .where(Tenancy.id.in_(ids["rent"]), RentAccount.purged_at.is_(None))
        )
        found.update({t_id: (address, None) for t_id, address in rents})
    if ids["tenancy"]:  # renewals and move-out (spec 9): the tenancy itself
        tenancies = await ctx.db.execute(
            select(Tenancy.id, property_address_expr())
            .join(Property, Property.id == Tenancy.property_id)
            .where(Tenancy.id.in_(ids["tenancy"]))
        )
        found.update({t_id: (address, None) for t_id, address in tenancies})
    for kind, lettings in (("application", Application), ("viewing", Viewing)):
        if ids[kind]:
            places = await ctx.db.execute(
                select(lettings.id, property_address_expr(), Listing.area_label)
                .join(Property, Property.id == lettings.property_id)
                .join(Listing, Listing.id == lettings.listing_id)
                .where(lettings.id.in_(ids[kind]))
            )
            found.update({p_id: (address, area) for p_id, address, area in places})
    return found


def _title_and_link(
    ctx: Ctx, row: Notification, target: tuple[str, str | None] | None
) -> tuple[str, str | None]:
    if target is None:
        return GONE_TITLE, None
    address, subject = target
    # A person who applied may have that role open still; both have only their own pages.
    tenant = ctx.role_key in ("tenant", "applicant")
    if row.target_type in CASE_LINKS:
        title = TITLES.get(row.type, "You have a new notification").format(
            address=address, reference=subject or ""
        )
        return title, CASE_LINKS[row.target_type].format(id=row.target_id)
    if row.type in LETTINGS_LINKS:
        title = lettings_title(row.type, address=address, area=subject or "")
        return title, LETTINGS_LINKS[row.type].format(id=row.target_id)
    title = TITLES.get(row.type, "You have a new notification").format(address=address)
    if row.target_type == "conversation":
        return (f"{title}: {subject}" if subject else title), f"/messages/{row.target_id}"
    if row.target_type == "rent":
        return title, RENT_LINK.format(id=row.target_id)
    if row.target_type == "tenancy":
        return title, tenancy_link(row.type, row.target_id, tenant=tenant)
    if tenant or not subject:
        return title, MY_AGREEMENTS_LINK
    return title, DOCUMENTS_LINK.format(id=subject)


def _mine(ctx: Ctx) -> list[ColumnElement[bool]]:
    return [Notification.recipient_user_id == ctx.user_id, Notification.agency_id == ctx.agency_id]


async def list_notifications(
    ctx: Ctx, *, unread: bool, limit: int, cursor: str | None
) -> Page[NotificationOut]:
    stmt = select(Notification).where(*_mine(ctx))
    if unread:
        stmt = stmt.where(Notification.read_at.is_(None))
    if cursor:
        at, id_ = decode_id_cursor(cursor)
        stmt = stmt.where(
            or_(
                Notification.created_at < at,
                and_(Notification.created_at == at, Notification.id < id_),
            )
        )
    stmt = stmt.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit + 1)
    rows = list((await ctx.db.execute(stmt)).scalars())
    more = len(rows) > limit
    rows = rows[:limit]
    targets = await _targets(ctx, rows)
    items = []
    for r in rows:
        title, link = _title_and_link(ctx, r, targets.get(r.target_id))
        items.append(
            NotificationOut(
                id=r.id,
                type=r.type,
                category=r.category,
                target_type=r.target_type,
                target_id=r.target_id,
                title=title,
                link=link,
                read_at=r.read_at,
                created_at=r.created_at,
            )
        )
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    return Page[NotificationOut](items=items, next_cursor=next_cursor)


async def summary(ctx: Ctx) -> NotificationSummaryOut:
    row = (
        await ctx.db.execute(
            select(
                func.count(),
                func.count().filter(Notification.category == "messages"),
            ).where(*_mine(ctx), Notification.read_at.is_(None))
        )
    ).one()
    return NotificationSummaryOut(unread=row[0], unread_messages=row[1])


async def mark_read(ctx: Ctx, notification_id: UUID) -> None:
    """Own entries only: anyone else's id is 404, like an unknown one."""
    found = (
        await ctx.db.execute(
            select(Notification.id).where(
                Notification.id == notification_id,
                *_mine(ctx),
            )
        )
    ).scalar_one_or_none()
    if found is None:
        raise NotFound("notification not found")
    await ctx.db.execute(
        update(Notification)
        .where(Notification.id == notification_id, Notification.read_at.is_(None))
        .values(read_at=func.now())
    )


async def mark_all_read(ctx: Ctx) -> None:
    await ctx.db.execute(
        update(Notification)
        .where(*_mine(ctx), Notification.read_at.is_(None))
        .values(read_at=func.now())
    )


async def mark_target_read(ctx: Ctx, type_: str, target_id: UUID) -> None:
    """Mark the caller's unread entries of one type for one target as read (opening a
    conversation clears its message notifications, spec section 7)."""
    await ctx.db.execute(
        update(Notification)
        .where(
            *_mine(ctx),
            Notification.type == type_,
            Notification.target_id == target_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=func.now())
    )


async def get_preferences(ctx: Ctx) -> PreferencesOut:
    rows = await ctx.db.execute(
        select(NotificationPreference.category, NotificationPreference.email_enabled).where(
            NotificationPreference.user_id == ctx.user_id
        )
    )
    chosen = {category: enabled for category, enabled in rows}
    return PreferencesOut(
        categories=[
            PreferenceOut(category=c, email_enabled=chosen.get(c, True)) for c in CATEGORIES
        ]
    )


async def set_preferences(ctx: Ctx, body: PreferencesIn) -> PreferencesOut:
    """Save each category's choice; each change is audited with ids and codes only."""
    for i, item in enumerate(body.categories):
        if item.category not in CATEGORIES:
            raise invalid(f"categories.{i}.category", UNKNOWN_CATEGORY, item.category)
    current: dict[str, bool] = {
        p.category: p.email_enabled for p in (await get_preferences(ctx)).categories
    }
    for item in body.categories:
        await ctx.db.execute(
            pg_insert(NotificationPreference)
            .values(user_id=ctx.user_id, category=item.category, email_enabled=item.email_enabled)
            .on_conflict_do_update(
                index_elements=["user_id", "category"],
                set_={"email_enabled": item.email_enabled, "updated_at": func.now()},
            )
        )
        if current.get(item.category) != item.email_enabled:
            current[item.category] = item.email_enabled
            await audit(
                ctx.db,
                agency_id=ctx.agency_id,
                actor_user_id=ctx.user_id,
                action="notification_preferences.update",
                outcome="allowed",
                target_type="user",
                target_id=str(ctx.user_id),
                metadata={"category": item.category, "email_enabled": item.email_enabled},
            )
    return await get_preferences(ctx)


async def list_deliveries(ctx: Ctx, *, limit: int, cursor: str | None) -> Page[DeliveryOut]:
    """The caller's own email attempts in the active workspace, last 90 days, newest first."""
    stmt = select(NotificationLog).where(
        NotificationLog.recipient_user_id == ctx.user_id,
        NotificationLog.agency_id == ctx.agency_id,
        NotificationLog.created_at >= _now() - timedelta(days=DELIVERY_DAYS),
    )
    if cursor:
        at, id_ = decode_id_cursor(cursor)
        stmt = stmt.where(
            or_(
                NotificationLog.created_at < at,
                and_(NotificationLog.created_at == at, NotificationLog.id < id_),
            )
        )
    stmt = stmt.order_by(NotificationLog.created_at.desc(), NotificationLog.id.desc()).limit(
        limit + 1
    )
    rows = list((await ctx.db.execute(stmt)).scalars())
    more = len(rows) > limit
    rows = rows[:limit]
    items = [
        DeliveryOut(
            id=r.id,
            type=r.type,
            channel=r.channel,
            status=r.status,
            created_at=r.created_at,
        )
        for r in rows
    ]
    next_cursor = encode_cursor(rows[-1].created_at, str(rows[-1].id)) if more else None
    return Page[DeliveryOut](items=items, next_cursor=next_cursor)
