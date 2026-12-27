from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    and_,
    case,
    exists,
    func,
    insert,
    literal,
    select,
    text,
    tuple_,
    update,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.access.models import User
from app.applications.models import (
    OPEN_APPLICATION_STATUSES,
    Application,
    ApplicationCheck,
    ApplicationPerson,
    CheckType,
)
from app.core.display import ERASED_PERSON
from app.listings.models import Listing
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.tenancies.models import Tenancy


@dataclass(frozen=True)
class ApplyListingRow:
    id: UUID
    agency_id: UUID
    property_id: UUID
    status: str
    accepting_applications: bool
    jurisdiction: str


@dataclass(frozen=True)
class CheckTypeRow:
    id: int
    key: str
    name: str
    applies_to: str
    required_in: list[str]
    position: int


@dataclass(frozen=True)
class ApplicationRow:
    id: UUID
    agency_id: UUID
    listing_id: UUID
    property_id: UUID
    lead_user_id: UUID
    status: str
    move_in_date: date
    children_count: int
    has_pets: bool
    pets_detail: str | None
    message: str | None
    decided_at: datetime | None
    decision_reason: str | None
    erased_at: datetime | None
    created_at: datetime
    headline: str
    area_label: str
    property_address: str
    jurisdiction: str
    approval_authority: str
    listing_rent_pence: int
    listing_rent_frequency: str
    decided_by_name: str | None
    listing_slug: str
    listing_status: str


@dataclass(frozen=True)
class PersonRow:
    id: UUID
    kind: str
    user_id: UUID | None
    full_name: str
    email: str | None
    employment_status: str | None
    annual_income_pence: int | None
    user_erased: bool


@dataclass(frozen=True)
class CheckRow:
    person_id: UUID
    check_type_key: str
    name: str
    required_in: list[str]
    status: str
    checked_by_name: str | None
    checked_at: datetime | None
    note: str | None
    follow_up_on: date | None


@dataclass(frozen=True)
class ApplicationListRow:
    id: UUID
    listing_id: UUID
    property_id: UUID
    property_address: str
    area_label: str
    headline: str
    lead_name: str
    status: str
    created_at: datetime
    viewer_is_landlord: bool


def _user_display_name(user: Any) -> ColumnElement[str | None]:
    return case((user.erased_at.is_not(None), literal(ERASED_PERSON)), else_=user.full_name)


def lead_name_expr() -> ColumnElement[str]:
    """Display name of an application's lead (erased application or user -> Erased person)."""
    lead_user = aliased(User)
    return (
        select(
            case(
                (
                    (Application.erased_at.is_not(None))
                    | (lead_user.erased_at.is_not(None))
                    | (ApplicationPerson.full_name == ""),
                    literal(ERASED_PERSON),
                ),
                else_=ApplicationPerson.full_name,
            )
        )
        .select_from(ApplicationPerson)
        .outerjoin(lead_user, lead_user.id == ApplicationPerson.user_id)
        .where(ApplicationPerson.application_id == Application.id, ApplicationPerson.kind == "lead")
        .scalar_subquery()
    )


async def get_listing_for_apply(
    db: AsyncSession, slug: str, *, for_update: bool
) -> ApplyListingRow | None:
    """Read (or lock) the listing row (needs the listing's agency scope set)."""
    stmt = (
        select(
            Listing.id,
            Listing.agency_id,
            Listing.property_id,
            Listing.status,
            Listing.accepting_applications,
            Property.jurisdiction,
        )
        .join(Property, Property.id == Listing.property_id)
        .where(Listing.slug == slug)
    )
    if for_update:
        stmt = stmt.with_for_update(of=Listing)
    row = (await db.execute(stmt)).one_or_none()
    return ApplyListingRow(*row) if row else None


@dataclass(frozen=True)
class ApplyUserRow:
    email: str
    full_name: str
    erased: bool


async def get_user_for_apply(db: AsyncSession, user_id: UUID) -> ApplyUserRow | None:
    """Read the applicant FOR SHARE: erasure locks the row FOR UPDATE, so an erasure either
    commits first (and apply sees `erased`) or waits until the application is visible."""
    stmt = (
        select(User.email, User.full_name, User.erased_at.is_not(None))
        .where(User.id == user_id)
        .with_for_update(read=True)
    )
    row = (await db.execute(stmt)).one_or_none()
    return ApplyUserRow(str(row[0]), row[1], row[2]) if row else None


async def set_user_name(db: AsyncSession, user_id: UUID, full_name: str) -> None:
    """The lead names themselves on the form: their account takes that name, so the tenancy and
    every later screen match what they typed. Self sign-up collects no name; this fills it too."""
    await db.execute(
        update(User)
        .where(User.id == user_id, User.full_name != full_name)
        .values(full_name=full_name)
    )


async def has_open_application(db: AsyncSession, listing_id: UUID, user_id: UUID) -> bool:
    stmt = select(
        exists().where(
            Application.listing_id == listing_id,
            Application.lead_user_id == user_id,
            Application.status.in_(OPEN_APPLICATION_STATUSES),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def insert_application(db: AsyncSession, values: dict[str, Any]) -> UUID:
    application_id: UUID = (
        await db.execute(insert(Application).values(**values).returning(Application.id))
    ).scalar_one()
    return application_id


async def insert_person(db: AsyncSession, values: dict[str, Any]) -> UUID:
    person_id: UUID = (
        await db.execute(insert(ApplicationPerson).values(**values).returning(ApplicationPerson.id))
    ).scalar_one()
    return person_id


async def list_check_types(db: AsyncSession) -> list[CheckTypeRow]:
    stmt = select(
        CheckType.id,
        CheckType.key,
        CheckType.name,
        CheckType.applies_to,
        CheckType.required_in,
        CheckType.position,
    ).order_by(CheckType.position, CheckType.id)
    return [CheckTypeRow(*r) for r in await db.execute(stmt)]


async def insert_pending_check(
    db: AsyncSession, *, agency_id: UUID, person_id: UUID, check_type_id: int
) -> None:
    await db.execute(
        insert(ApplicationCheck).values(
            agency_id=agency_id, application_person_id=person_id, check_type_id=check_type_id
        )
    )


async def get_application(
    db: AsyncSession, application_id: UUID, *, for_update: bool = False
) -> ApplicationRow | None:
    decider = aliased(User)
    stmt = (
        select(
            Application.id,
            Application.agency_id,
            Application.listing_id,
            Application.property_id,
            Application.lead_user_id,
            Application.status,
            Application.move_in_date,
            Application.children_count,
            Application.has_pets,
            Application.pets_detail,
            Application.message,
            Application.decided_at,
            Application.decision_reason,
            Application.erased_at,
            Application.created_at,
            Listing.headline,
            Listing.area_label,
            property_address_expr(),
            Property.jurisdiction,
            Property.approval_authority,
            Listing.rent_pence,
            Listing.rent_frequency,
            _user_display_name(decider),
            Listing.slug,
            Listing.status,
        )
        .join(Listing, Listing.id == Application.listing_id)
        .join(Property, Property.id == Application.property_id)
        .outerjoin(decider, decider.id == Application.decided_by)
        .where(Application.id == application_id)
    )
    if for_update:
        stmt = stmt.with_for_update(of=Application)
    row = (await db.execute(stmt)).one_or_none()
    return ApplicationRow(*row) if row else None


async def list_people(db: AsyncSession, application_id: UUID) -> list[PersonRow]:
    kind_order = case(
        (ApplicationPerson.kind == "lead", 0),
        (ApplicationPerson.kind == "joint_applicant", 1),
        else_=2,
    )
    stmt = (
        select(
            ApplicationPerson.id,
            ApplicationPerson.kind,
            ApplicationPerson.user_id,
            ApplicationPerson.full_name,
            ApplicationPerson.email,
            ApplicationPerson.employment_status,
            ApplicationPerson.annual_income_pence,
            func.coalesce(User.erased_at.is_not(None), False),
        )
        .outerjoin(User, User.id == ApplicationPerson.user_id)
        .where(ApplicationPerson.application_id == application_id)
        .order_by(kind_order, ApplicationPerson.created_at, ApplicationPerson.id)
    )
    return [PersonRow(*r) for r in await db.execute(stmt)]


async def list_checks(db: AsyncSession, application_id: UUID) -> list[CheckRow]:
    checker = aliased(User)
    stmt = (
        select(
            ApplicationCheck.application_person_id,
            CheckType.key,
            CheckType.name,
            CheckType.required_in,
            ApplicationCheck.status,
            _user_display_name(checker),
            ApplicationCheck.checked_at,
            ApplicationCheck.note,
            ApplicationCheck.follow_up_on,
        )
        .join(CheckType, CheckType.id == ApplicationCheck.check_type_id)
        .join(ApplicationPerson, ApplicationPerson.id == ApplicationCheck.application_person_id)
        .outerjoin(checker, checker.id == ApplicationCheck.checked_by)
        .where(ApplicationPerson.application_id == application_id)
        .order_by(CheckType.position)
    )
    return [CheckRow(*r) for r in await db.execute(stmt)]


async def tenancy_for_application(db: AsyncSession, application_id: UUID) -> UUID | None:
    stmt = select(Tenancy.id).where(Tenancy.application_id == application_id)
    tenancy_id: UUID | None = (await db.execute(stmt)).scalar_one_or_none()
    return tenancy_id


async def list_applications(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    viewer_id: UUID,
    property_id: UUID | None,
    status: str | None,
    limit: int,
    after: tuple[datetime, UUID] | None,
) -> list[ApplicationListRow]:
    viewer_is_landlord = exists().where(
        PropertyLandlord.property_id == Application.property_id,
        PropertyLandlord.user_id == viewer_id,
    )
    stmt = (
        select(
            Application.id,
            Application.listing_id,
            Application.property_id,
            property_address_expr(),
            Listing.area_label,
            Listing.headline,
            lead_name_expr(),
            Application.status,
            Application.created_at,
            viewer_is_landlord,
        )
        .join(Listing, Listing.id == Application.listing_id)
        .join(Property, Property.id == Application.property_id)
        .order_by(Application.created_at.desc(), Application.id.desc())
        .limit(limit)
    )
    if visible is not None:
        stmt = stmt.where(Application.id.in_(visible))
    if property_id is not None:
        stmt = stmt.where(Application.property_id == property_id)
    if status is not None:
        stmt = stmt.where(Application.status == status)
    if after:
        stmt = stmt.where(
            tuple_(Application.created_at, Application.id)
            < tuple_(literal(after[0]), literal(after[1]))
        )
    return [ApplicationListRow(*r) for r in await db.execute(stmt)]


async def withdraw(db: AsyncSession, application_id: UUID) -> bool:
    """Conditional update: True only if the application was still open."""
    stmt = (
        update(Application)
        .where(Application.id == application_id, Application.status.in_(OPEN_APPLICATION_STATUSES))
        .values(status="withdrawn", withdrawn_at=func.now(), updated_at=func.now())
        .returning(Application.id)
    )
    return (await db.execute(stmt)).first() is not None


async def person_in_application(db: AsyncSession, application_id: UUID, person_id: UUID) -> bool:
    stmt = select(
        exists().where(
            ApplicationPerson.id == person_id, ApplicationPerson.application_id == application_id
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def record_check(
    db: AsyncSession,
    *,
    person_id: UUID,
    check_type_key: str,
    status: str,
    checked_by: UUID,
    note: str | None,
    follow_up_on: date | None,
) -> bool:
    """Record a result on an existing check row; False if the check does not apply."""
    type_id = select(CheckType.id).where(CheckType.key == check_type_key).scalar_subquery()
    stmt = (
        update(ApplicationCheck)
        .where(
            and_(
                ApplicationCheck.application_person_id == person_id,
                ApplicationCheck.check_type_id == type_id,
            )
        )
        .values(
            status=status,
            checked_by=checked_by,
            checked_at=func.now(),
            note=note,
            follow_up_on=follow_up_on,
        )
        .returning(ApplicationCheck.application_person_id)
    )
    return (await db.execute(stmt)).first() is not None


async def mark_under_review(db: AsyncSession, application_id: UUID) -> None:
    await db.execute(
        update(Application)
        .where(Application.id == application_id, Application.status == "submitted")
        .values(status="under_review", updated_at=func.now())
    )


async def applicant_membership_status(
    db: AsyncSession, agency_id: UUID, user_id: UUID
) -> str | None:
    """Status of the user's applicant membership in this agency (None if there is none).
    RLS also shows the user's own memberships elsewhere, so the agency is filtered here."""
    status: str | None = (
        await db.execute(
            text(
                "SELECT m.status FROM memberships m JOIN roles r ON r.id = m.role_id "
                "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = 'applicant'"
            ),
            {"a": agency_id, "u": user_id},
        )
    ).scalar_one_or_none()
    return status


async def applicant_removed_by_staff(db: AsyncSession, agency_id: UUID, user_id: UUID) -> bool:
    """True when the applicant membership was removed other than by data retention (a retention
    removal does not stop the person applying again)."""
    banned = (
        await db.execute(
            text(
                "SELECT 1 FROM memberships m JOIN roles r ON r.id = m.role_id "
                "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = 'applicant' "
                "AND m.status = 'removed' AND NOT m.removed_by_retention"
            ),
            {"a": agency_id, "u": user_id},
        )
    ).first()
    return banned is not None


async def is_work_account(db: AsyncSession, user_id: UUID) -> bool:
    """True for an active agency admin or staff member of any agency, and for a platform
    operator: they use a personal account to apply or ask to view (spec 12, D96). Needs the
    user scope set, which shows the person's own memberships everywhere."""
    found = await db.execute(
        text(
            "SELECT 1 FROM memberships m JOIN roles r ON r.id = m.role_id "
            "WHERE m.user_id = :u AND m.status = 'active' "
            "AND r.key IN ('agency_admin', 'agency_staff') "
            "UNION ALL SELECT 1 FROM platform_operators WHERE user_id = :u LIMIT 1"
        ),
        {"u": user_id},
    )
    return found.first() is not None


async def manages_listing(
    db: AsyncSession, *, agency_id: UUID, property_id: UUID, user_id: UUID
) -> bool:
    """True for someone who runs the listing: the workspace owner, agency admin or staff
    (invited or active), or a landlord of the property. They cannot apply for it or ask to
    view it. Needs the agency scope set."""
    found = (
        await db.execute(
            text(
                "SELECT 1 FROM memberships m JOIN roles r ON r.id = m.role_id "
                "WHERE m.agency_id = :a AND m.user_id = :u AND m.status <> 'removed' "
                "AND r.key IN ('owner_landlord', 'agency_admin', 'agency_staff') "
                "UNION ALL SELECT 1 FROM property_landlords "
                "WHERE property_id = :p AND user_id = :u LIMIT 1"
            ),
            {"a": agency_id, "p": property_id, "u": user_id},
        )
    ).first()
    return found is not None
