"""Person lookups. Every query runs under the caller's agency scope (row-level security), so
only this agency's rows are seen; other agencies are reached only through the boolean
`person_other_agency_membership` function."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import exists, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Agency, Membership, Permission, Role, User, role_permissions
from app.agreements.models import CLOSED_STATUSES, Agreement, AgreementSigner
from app.applications.models import OPEN_APPLICATION_STATUSES, Application, ApplicationPerson
from app.complaints.models import Complaint
from app.inspections.models import Inspection, InspectionUpdate
from app.issues.models import Issue
from app.marketplace.models import PlatformOperator
from app.messages.models import Conversation, Message
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.rent.models import RentAccount, RentEntry
from app.tenancies.models import Tenancy, TenancyTenant
from app.viewings.models import OPEN_VIEWING_STATUSES, Viewing

STAFF_PERMISSION = "people.view"  # held only by agency staff roles


@dataclass(frozen=True)
class UserRecord:
    id: UUID
    cognito_sub: str
    full_name: str
    email: str
    phone: str | None
    erased_at: datetime | None


@dataclass(frozen=True)
class LinkRow:
    id: UUID
    property_address: str
    status: str


async def is_known_to_agency(db: AsyncSession, agency_id: UUID, user_id: UUID) -> bool:
    """Any membership (even removed), application person, tenancy tenant or landlord link."""
    stmt = select(
        or_(
            exists().where(Membership.agency_id == agency_id, Membership.user_id == user_id),
            exists().where(ApplicationPerson.user_id == user_id),
            exists().where(TenancyTenant.user_id == user_id),
            exists().where(PropertyLandlord.user_id == user_id),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def is_platform_operator(db: AsyncSession, user_id: UUID) -> bool:
    found = await db.execute(
        select(PlatformOperator.user_id).where(PlatformOperator.user_id == user_id)
    )
    return found.first() is not None


async def get_user_record(
    db: AsyncSession, user_id: UUID, *, for_update: bool = False
) -> UserRecord | None:
    stmt = select(
        User.id, User.cognito_sub, User.full_name, User.email, User.phone, User.erased_at
    ).where(User.id == user_id)
    if for_update:
        stmt = stmt.with_for_update(of=User)
    row = (await db.execute(stmt)).one_or_none()
    return UserRecord(*row) if row else None


async def memberships(db: AsyncSession, agency_id: UUID, user_id: UUID) -> list[tuple[str, str]]:
    stmt = (
        select(Role.key, Membership.status)
        .join(Role, Role.id == Membership.role_id)
        .where(
            Membership.agency_id == agency_id,
            Membership.user_id == user_id,
            Membership.status != "removed",
        )
        .order_by(Role.id)
    )
    return [(r[0], r[1]) for r in await db.execute(stmt)]


async def tenancies(db: AsyncSession, user_id: UUID) -> list[LinkRow]:
    stmt = (
        select(Tenancy.id, property_address_expr(), Tenancy.status)
        .join(TenancyTenant, TenancyTenant.tenancy_id == Tenancy.id)
        .join(Property, Property.id == Tenancy.property_id)
        .where(TenancyTenant.user_id == user_id)
        .order_by(Tenancy.start_date.desc(), Tenancy.id)
    )
    return [LinkRow(*r) for r in await db.execute(stmt)]


async def applications(db: AsyncSession, user_id: UUID) -> list[LinkRow]:
    stmt = (
        select(Application.id, property_address_expr(), Application.status)
        .join(ApplicationPerson, ApplicationPerson.application_id == Application.id)
        .join(Property, Property.id == Application.property_id)
        .where(ApplicationPerson.user_id == user_id)
        .order_by(Application.created_at.desc(), Application.id)
    )
    return [LinkRow(*r) for r in await db.execute(stmt)]


async def has_active_tenancy(db: AsyncSession, user_id: UUID) -> bool:
    stmt = select(
        exists().where(
            TenancyTenant.user_id == user_id,
            TenancyTenant.tenancy_id == Tenancy.id,
            Tenancy.status == "active",
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def has_open_application(db: AsyncSession, user_id: UUID, email: str) -> bool:
    """Same match as the erasure blanking: by user id or by email."""
    stmt = select(
        exists().where(
            or_(
                ApplicationPerson.user_id == user_id,
                func.lower(ApplicationPerson.email) == email.lower(),
            ),
            ApplicationPerson.application_id == Application.id,
            Application.status.in_(OPEN_APPLICATION_STATUSES),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def has_open_viewing(db: AsyncSession, user_id: UUID) -> bool:
    """A requested or booked viewing in the scoped agency (row-level security)."""
    stmt = select(
        exists().where(
            Viewing.requester_user_id == user_id, Viewing.status.in_(OPEN_VIEWING_STATUSES)
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def has_open_agreement(db: AsyncSession, user_id: UUID) -> bool:
    """A current signer record on an agreement still in progress (scoped agency)."""
    stmt = select(
        exists().where(
            AgreementSigner.user_id == user_id,
            AgreementSigner.removed_at.is_(None),
            AgreementSigner.agreement_id == Agreement.id,
            Agreement.status.not_in(CLOSED_STATUSES),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def has_open_complaint(db: AsyncSession, user_id: UUID) -> bool:
    """A complaint they made that has not reached an outcome (scoped agency, spec 8a 10.2)."""
    stmt = select(
        exists().where(Complaint.complainant_user_id == user_id, Complaint.status != "closed")
    )
    return bool((await db.execute(stmt)).scalar_one())


@dataclass(frozen=True)
class KeptCase:
    """An issue they reported or a complaint they made, not yet purged (spec 8a 10.2)."""

    kind: str
    tenancy_status: str | None
    ended_on: date | None
    status: str
    last_activity_at: datetime
    closed_at: datetime | None


async def kept_cases(db: AsyncSession, user_id: UUID) -> list[KeptCase]:
    issues = await db.execute(
        select(Tenancy.status, Tenancy.ended_on, Issue.status, Issue.last_activity_at)
        .outerjoin(Tenancy, Tenancy.id == Issue.tenancy_id)
        .where(Issue.reported_by == user_id, Issue.purged_at.is_(None))
    )
    complaints = await db.execute(
        select(Complaint.status, Complaint.last_activity_at, Complaint.closed_at).where(
            Complaint.complainant_user_id == user_id, Complaint.purged_at.is_(None)
        )
    )
    return [KeptCase("issue", t, e, s, at, None) for t, e, s, at in issues] + [
        KeptCase("complaint", None, None, s, at, closed) for s, at, closed in complaints
    ]


@dataclass(frozen=True)
class KeptInspection:
    """An inspection the person replied to or commented on, not yet purged (spec 8b 10.2)."""

    tenancy_status: str | None
    ended_on: date | None
    status: str
    last_activity_at: datetime


async def kept_inspections(db: AsyncSession, user_id: UUID) -> list[KeptInspection]:
    rows = await db.execute(
        select(Tenancy.status, Tenancy.ended_on, Inspection.status, Inspection.last_activity_at)
        .outerjoin(Tenancy, Tenancy.id == Inspection.tenancy_id)
        .where(
            Inspection.purged_at.is_(None),
            Inspection.id.in_(
                select(InspectionUpdate.inspection_id).where(
                    InspectionUpdate.author_user_id == user_id,
                    InspectionUpdate.kind.in_(("response", "comment")),
                )
            ),
        )
    )
    return [KeptInspection(t, e, s, at) for t, e, s, at in rows]


@dataclass(frozen=True)
class KeptRent:
    """A tracked tenancy the person is a tenant of, not yet purged (spec 6a, section 7)."""

    tenancy_status: str
    ended_on: date | None
    last_entry_at: datetime | None


async def kept_rent(db: AsyncSession, user_id: UUID) -> list[KeptRent]:
    last_entry = (
        select(
            func.max(
                func.greatest(
                    RentEntry.created_at,
                    func.coalesce(RentEntry.reversed_at, RentEntry.created_at),
                )
            )
        )
        .where(RentEntry.tenancy_id == Tenancy.id)
        .scalar_subquery()
    )
    rows = await db.execute(
        select(Tenancy.status, Tenancy.ended_on, last_entry)
        .join(RentAccount, RentAccount.tenancy_id == Tenancy.id)
        .where(
            RentAccount.purged_at.is_(None),
            Tenancy.id.in_(
                select(TenancyTenant.tenancy_id).where(TenancyTenant.user_id == user_id)
            ),
        )
    )
    return [KeptRent(s, e, at) for s, e, at in rows]


@dataclass(frozen=True)
class KeptAgreement:
    status: str
    tenancy_status: str
    ended_on: date | None
    cancelled_at: datetime | None
    tenancy_cancelled_at: datetime | None


async def kept_agreements(db: AsyncSession, user_id: UUID) -> list[KeptAgreement]:
    """Closed agreements the person signed (any signer record) whose files are still kept."""
    stmt = (
        select(
            Agreement.status,
            Tenancy.status,
            Tenancy.ended_on,
            Agreement.cancelled_at,
            Tenancy.cancelled_at,
        )
        .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
        .where(
            Agreement.files_purged_at.is_(None),
            Agreement.status.in_(CLOSED_STATUSES),
            Agreement.id.in_(
                select(AgreementSigner.agreement_id).where(AgreementSigner.user_id == user_id)
            ),
        )
    )
    return [KeptAgreement(*r) for r in await db.execute(stmt)]


@dataclass(frozen=True)
class KeptConversation:
    kind: str
    tenancy_status: str | None
    ended_on: date | None
    cancelled_at: datetime | None
    last_message_at: datetime
    messages: int


async def kept_conversations(db: AsyncSession, user_id: UUID) -> list[KeptConversation]:
    """Conversations (scoped agency) not yet purged in which the person sent messages, with how
    many of theirs are kept (messages spec 10.2)."""
    stmt = (
        select(
            Conversation.kind,
            Tenancy.status,
            Tenancy.ended_on,
            Tenancy.cancelled_at,
            Conversation.last_message_at,
            func.count(Message.id),
        )
        .join(Message, Message.conversation_id == Conversation.id)
        .outerjoin(Tenancy, Tenancy.id == Conversation.tenancy_id)
        .where(Conversation.purged_at.is_(None), Message.sender_user_id == user_id)
        .group_by(Conversation.id, Tenancy.id)
    )
    return [KeptConversation(*r) for r in await db.execute(stmt)]


async def has_other_agency_membership(db: AsyncSession, user_id: UUID) -> bool:
    """Access in another workspace that the person accepted, or that came from their own act
    (an application there). A row another workspace made and the person never accepted does
    not count (spec 12, D60)."""
    stmt = text("SELECT person_other_agency_membership(:u)")
    return bool((await db.execute(stmt, {"u": user_id})).scalar_one())


async def remove_unaccepted_elsewhere(db: AsyncSession, user_id: UUID) -> None:
    """Remove the rows other workspaces made for a person who has just been erased and never
    accepted there (spec 12, D60). The function refuses anyone whose data is not erased."""
    await db.execute(text("SELECT person_remove_unaccepted_elsewhere(:u)"), {"u": user_id})


async def is_staff_member(db: AsyncSession, agency_id: UUID, user_id: UUID) -> bool:
    """An active or pending membership whose role carries a staff-only permission.

    The owner of a self-managed workspace holds an inherited agency_admin-like role there, but
    is not "staff": that membership is excluded, so the owner is erasable once the workspace
    has no properties (spec 4.5)."""
    owns_this_workspace = exists().where(
        Agency.id == agency_id, Agency.owner_user_id == user_id, Agency.kind == "self_managed"
    )
    stmt = select(
        exists().where(
            ~owns_this_workspace,
            Membership.agency_id == agency_id,
            Membership.user_id == user_id,
            Membership.status.in_(("active", "pending")),
            role_permissions.c.role_id == Membership.role_id,
            role_permissions.c.permission_id == Permission.id,
            Permission.key == STAFF_PERMISSION,
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def owns_workspace_with_properties(db: AsyncSession, agency_id: UUID, user_id: UUID) -> bool:
    """The person owns the scoped self-managed workspace and it has any property (archived
    or not). Only the scoped agency is checked: elsewhere the `other_agency` blocker already
    applies, and another agency must not learn about the person's own workspace."""
    stmt = select(
        exists().where(
            Agency.id == agency_id,
            Agency.kind == "self_managed",
            Agency.owner_user_id == user_id,
        )
        & exists().where(Property.agency_id == agency_id)
    )
    return bool((await db.execute(stmt)).scalar_one())


async def led_application_ids(db: AsyncSession, user_id: UUID) -> list[UUID]:
    stmt = select(Application.id).where(Application.lead_user_id == user_id)
    return list((await db.execute(stmt)).scalars())


# A removed team row (alias `m`) that a role change ended: the person did not lose access, they
# were given the other role, so the row is not "Access removed" and cannot be restored (spec 12,
# D82). A change of role ends the row and writes its audit row in one transaction, so the two
# times are the same; an operator making a team member an admin leaves the live admin row.
REPLACED_ROLE = """(
    m.status = 'removed'
    AND m.role_id IN (SELECT id FROM roles WHERE key IN ('agency_admin', 'agency_staff'))
    AND (
      EXISTS (
        SELECT 1 FROM memberships live JOIN roles lr ON lr.id = live.role_id
        WHERE live.agency_id = m.agency_id AND live.user_id = m.user_id
          AND live.status <> 'removed' AND lr.key IN ('agency_admin', 'agency_staff')
      )
      OR EXISTS (
        SELECT 1 FROM audit_log al
        WHERE al.agency_id = m.agency_id AND al.outcome = 'allowed'
          AND al.action = 'member.role_change' AND al.target_type = 'membership'
          AND al.target_id = m.id::text AND al.created_at >= m.status_changed_at
      )
    )
)"""

# The same add or invite asked for again: audited, but nothing was added or sent, so it is no
# step in the person's history. `al` is the audit row.
NOTHING_DONE = (
    "(al.action = 'member.invite' AND al.metadata->>'sent' = 'false' "
    "AND al.metadata->>'added' = 'false')"
)

# The audit actions that make up a person's access history (spec 12, D28).
ACCESS_ACTIONS = (
    "member.invite",
    "member.resend_invite",
    "membership.activate",
    "member.remove",
    "member.restore",
    "member.role_change",
    "member.leave",
)


async def access_rows(db: AsyncSession, agency_id: UUID, user_id: UUID) -> list[Any]:
    """The person's memberships in this agency, every role and every status: id, role,
    status, invite_sent_at, status_changed_at, and `replaced` for a role that a change of
    role ended (its history is still the person's; it is not a role they lost)."""
    rows = await db.execute(
        text(
            "SELECT m.id, r.key AS role, m.status, m.invite_sent_at, "  # noqa: S608 - constant
            "m.status_changed_at, "
            f"{REPLACED_ROLE} AS replaced "
            "FROM memberships m JOIN roles r ON r.id = m.role_id "
            "WHERE m.agency_id = :a AND m.user_id = :u ORDER BY r.id, m.id"
        ),
        {"a": agency_id, "u": user_id},
    )
    return list(rows)


async def access_history(
    db: AsyncSession, agency_id: UUID, membership_ids: list[UUID], limit: int = 50
) -> list[Any]:
    """The audit rows about these memberships, newest first: created_at, action, to_role
    (a role change's new role), by_name (empty for an erased or unknown actor). Ids and
    role keys only are stored; the name is joined here.

    The action is the audit action, except that a person added with no invite reads
    `member.add`, and the first invite sent to them after that reads `member.invite` (it is
    stored as a resend). Rows from before the `sent` flag read as they are stored."""
    if not membership_ids:
        return []
    rows = await db.execute(
        text(
            "WITH steps AS (SELECT id, metadata->>'sent' AS sent, "  # noqa: S608 - constant
            "lag(metadata->>'sent') "
            "OVER (PARTITION BY target_id ORDER BY created_at, id) AS sent_before "
            "FROM audit_log al WHERE agency_id = :a AND outcome = 'allowed' "
            "AND target_type = 'membership' AND target_id = ANY(:ids) "
            "AND action IN ('member.invite', 'member.resend_invite', 'member.restore') "
            f"AND {NOTHING_DONE} IS NOT TRUE) "
            "SELECT al.created_at, "
            "CASE WHEN al.action = 'member.invite' AND s.sent = 'false' "
            "AND al.metadata->>'added' = 'true' THEN 'member.add' "
            "WHEN al.action = 'member.resend_invite' AND s.sent_before = 'false' "
            "THEN 'member.invite' ELSE al.action END AS action, "
            "al.metadata->>'to' AS to_role, "
            "coalesce(CASE WHEN au.erased_at IS NULL THEN au.full_name END, '') AS by_name "
            "FROM audit_log al LEFT JOIN users au ON au.id = al.actor_user_id "
            "LEFT JOIN steps s ON s.id = al.id "
            "WHERE al.agency_id = :a AND al.outcome = 'allowed' "
            "AND al.target_type = 'membership' "
            "AND al.target_id = ANY(:ids) AND al.action = ANY(:actions) "
            f"AND {NOTHING_DONE} IS NOT TRUE "
            "ORDER BY al.created_at DESC, al.id DESC LIMIT :lim"
        ),
        {
            "a": agency_id,
            "ids": [str(i) for i in membership_ids],
            "actions": list(ACCESS_ACTIONS),
            "lim": limit,
        },
    )
    return list(rows)
