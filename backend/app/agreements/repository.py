"""Agreement queries. Every query runs under the caller's agency scope (row-level security)."""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, case, delete, exists, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.access.models import User
from app.access.shown import shown_name
from app.agreements.models import (
    CLOSED_STATUSES,
    Agreement,
    AgreementEvent,
    AgreementFile,
    AgreementSigner,
)
from app.properties.address import property_address_expr
from app.properties.models import Property
from app.tenancies.models import Tenancy, TenancyTenant


@dataclass(frozen=True)
class AgreementRow:
    id: UUID
    agency_id: UUID
    tenancy_id: UUID
    status: str
    title: str | None
    document_type: str | None
    jurisdiction: str
    signing_deadline: date | None
    landlord_approval_required: bool
    landlord_approved_at: datetime | None
    released_at: datetime | None
    released_by: UUID | None
    completed_at: datetime | None
    executed_file_id: UUID | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    files_purged_at: datetime | None
    created_at: datetime
    updated_at: datetime
    property_id: UUID
    property_address: str
    tenancy_status: str


_AGREEMENT_COLUMNS = (
    Agreement.id,
    Agreement.agency_id,
    Agreement.tenancy_id,
    Agreement.status,
    Agreement.title,
    Agreement.document_type,
    Agreement.jurisdiction,
    Agreement.signing_deadline,
    Agreement.landlord_approval_required,
    Agreement.landlord_approved_at,
    Agreement.released_at,
    Agreement.released_by,
    Agreement.completed_at,
    Agreement.executed_file_id,
    Agreement.cancelled_at,
    Agreement.cancel_reason,
    Agreement.files_purged_at,
    Agreement.created_at,
    Agreement.updated_at,
    Tenancy.property_id,
    property_address_expr(),
    Tenancy.status,
)


def _agreements() -> Select[Any]:
    return (
        select(*_AGREEMENT_COLUMNS)
        .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
        .join(Property, Property.id == Tenancy.property_id)
    )


@dataclass(frozen=True)
class SignerRow:
    id: UUID
    party: str
    tenancy_tenant_id: UUID | None
    user_id: UUID | None
    label: str | None
    status: str
    current_file_id: UUID | None
    correction_reason: str | None
    accepted_at: datetime | None
    created_at: datetime
    user_name: str | None
    user_erased: bool
    invite_name: str | None


@dataclass(frozen=True)
class FileRow:
    id: UUID
    kind: str
    version_no: int
    version_label: str | None
    supersedes_file_id: UUID | None
    signed_against_file_id: UUID | None
    signer_id: UUID | None
    uploaded_by: UUID
    uploaded_on_behalf_of_signer_id: UUID | None
    on_behalf_reason: str | None
    object_key: str
    display_filename: str
    content_type: str
    size_bytes: int
    sha256: str
    scan_status: str
    purged_at: datetime | None
    created_at: datetime
    uploader_name: str
    uploader_erased: bool


@dataclass(frozen=True)
class EventRow:
    id: UUID
    action: str
    actor_user_id: UUID | None
    file_id: UUID | None
    signer_id: UUID | None
    reason: str | None
    created_at: datetime
    actor_name: str | None
    actor_erased: bool


async def insert_agreement(
    db: AsyncSession,
    *,
    agency_id: UUID,
    tenancy_id: UUID,
    jurisdiction: str,
    approval_required: bool,
) -> UUID:
    stmt = (
        insert(Agreement)
        .values(
            agency_id=agency_id,
            tenancy_id=tenancy_id,
            jurisdiction=jurisdiction,
            landlord_approval_required=approval_required,
        )
        .returning(Agreement.id)
    )
    agreement_id: UUID = (await db.execute(stmt)).scalar_one()
    return agreement_id


async def get_agreement(
    db: AsyncSession, agreement_id: UUID, *, for_update: bool = False
) -> AgreementRow | None:
    stmt = _agreements().where(Agreement.id == agreement_id)
    if for_update:
        stmt = stmt.with_for_update(of=Agreement)
    row = (await db.execute(stmt)).one_or_none()
    return AgreementRow(*row) if row else None


async def tenancy_of(db: AsyncSession, agreement_id: UUID) -> tuple[UUID, UUID] | None:
    """(tenancy id, property id) of an agreement, without locks."""
    stmt = (
        select(Agreement.tenancy_id, Tenancy.property_id)
        .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
        .where(Agreement.id == agreement_id)
    )
    row = (await db.execute(stmt)).one_or_none()
    return (row[0], row[1]) if row else None


async def open_agreement_id(db: AsyncSession, tenancy_id: UUID) -> UUID | None:
    """The tenancy's agreement that is not cancelled (at most one), or None."""
    stmt = select(Agreement.id).where(
        Agreement.tenancy_id == tenancy_id, Agreement.status != "cancelled"
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def latest_for_tenancy(db: AsyncSession, tenancy_id: UUID) -> UUID | None:
    """The open agreement, else the most recently cancelled one."""
    stmt = (
        select(Agreement.id)
        .where(Agreement.tenancy_id == tenancy_id)
        .order_by((Agreement.status == "cancelled").asc(), Agreement.created_at.desc())
        .limit(1)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def statuses_for_tenancies(db: AsyncSession, tenancy_ids: list[UUID]) -> dict[UUID, str]:
    """The open agreement's status per tenancy (cancelled-only tenancies are absent)."""
    if not tenancy_ids:
        return {}
    stmt = select(Agreement.tenancy_id, Agreement.status).where(
        Agreement.tenancy_id.in_(tenancy_ids), Agreement.status != "cancelled"
    )
    return {r[0]: r[1] for r in await db.execute(stmt)}


async def update_agreement(db: AsyncSession, agreement_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(Agreement)
        .where(Agreement.id == agreement_id)
        .values(**values, updated_at=func.now())
    )


async def has_files_or_events(db: AsyncSession, agreement_id: UUID) -> bool:
    stmt = select(
        or_(
            exists().where(AgreementFile.agreement_id == agreement_id),
            exists().where(AgreementEvent.agreement_id == agreement_id),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def any_has_files_or_events(db: AsyncSession, tenancy_id: UUID) -> bool:
    """True when any agreement of the tenancy, cancelled ones included, has files or events."""
    ids = select(Agreement.id).where(Agreement.tenancy_id == tenancy_id)
    stmt = select(
        or_(
            exists().where(AgreementFile.agreement_id.in_(ids)),
            exists().where(AgreementEvent.agreement_id.in_(ids)),
        )
    )
    return bool((await db.execute(stmt)).scalar_one())


async def delete_agreement(db: AsyncSession, agreement_id: UUID) -> None:
    await db.execute(delete(Agreement).where(Agreement.id == agreement_id))


# --- Signers ------------------------------------------------------------------------------------

_SignerUser = aliased(User)


async def list_signers(db: AsyncSession, agreement_id: UUID) -> list[SignerRow]:
    """The current signer set (removed ones are history only), tenants first."""
    stmt = (
        select(
            AgreementSigner.id,
            AgreementSigner.party,
            AgreementSigner.tenancy_tenant_id,
            AgreementSigner.user_id,
            AgreementSigner.label,
            AgreementSigner.status,
            AgreementSigner.current_file_id,
            AgreementSigner.correction_reason,
            AgreementSigner.accepted_at,
            AgreementSigner.created_at,
            # What this workspace may read (spec 12, D47): the typed name until they accept.
            shown_name(AgreementSigner.agency_id, AgreementSigner.user_id),
            _SignerUser.erased_at.is_not(None),
            TenancyTenant.invite_full_name,
        )
        .outerjoin(_SignerUser, _SignerUser.id == AgreementSigner.user_id)
        .outerjoin(TenancyTenant, TenancyTenant.id == AgreementSigner.tenancy_tenant_id)
        .where(AgreementSigner.agreement_id == agreement_id, AgreementSigner.removed_at.is_(None))
        .order_by(
            case(
                (AgreementSigner.party == "tenant", 0),
                (AgreementSigner.party == "landlord", 1),
                else_=2,
            ),
            TenancyTenant.is_lead.desc().nulls_last(),
            TenancyTenant.created_at,
            AgreementSigner.created_at,
            AgreementSigner.label,
            AgreementSigner.id,
        )
    )
    return [SignerRow(*r) for r in await db.execute(stmt)]


async def insert_signer(db: AsyncSession, values: dict[str, Any]) -> UUID:
    stmt = insert(AgreementSigner).values(**values).returning(AgreementSigner.id)
    signer_id: UUID = (await db.execute(stmt)).scalar_one()
    return signer_id


async def update_signer(db: AsyncSession, signer_id: UUID, values: dict[str, Any]) -> None:
    await db.execute(
        update(AgreementSigner)
        .where(AgreementSigner.id == signer_id)
        .values(**values, updated_at=func.now())
    )


async def remove_signers(db: AsyncSession, agreement_id: UUID) -> int:
    """Retire the current signer set (a new unsigned version, spec section 3). Their files and
    events stay as history; the next release creates a fresh set, all awaiting."""
    rows = await db.execute(
        update(AgreementSigner)
        .where(AgreementSigner.agreement_id == agreement_id, AgreementSigner.removed_at.is_(None))
        .values(removed_at=func.now(), updated_at=func.now())
        .returning(AgreementSigner.id)
    )
    return len(rows.all())


# --- Files --------------------------------------------------------------------------------------

_Uploader = aliased(User)
_FILE_COLUMNS = (
    AgreementFile.id,
    AgreementFile.kind,
    AgreementFile.version_no,
    AgreementFile.version_label,
    AgreementFile.supersedes_file_id,
    AgreementFile.signed_against_file_id,
    AgreementFile.signer_id,
    AgreementFile.uploaded_by,
    AgreementFile.uploaded_on_behalf_of_signer_id,
    AgreementFile.on_behalf_reason,
    AgreementFile.object_key,
    AgreementFile.display_filename,
    AgreementFile.content_type,
    AgreementFile.size_bytes,
    AgreementFile.sha256,
    AgreementFile.scan_status,
    AgreementFile.purged_at,
    AgreementFile.created_at,
    _Uploader.full_name,
    _Uploader.erased_at.is_not(None),
)


async def list_files(db: AsyncSession, agreement_id: UUID) -> list[FileRow]:
    stmt = (
        select(*_FILE_COLUMNS)
        .join(_Uploader, _Uploader.id == AgreementFile.uploaded_by)
        .where(AgreementFile.agreement_id == agreement_id)
        .order_by(AgreementFile.created_at, AgreementFile.id)
    )
    return [FileRow(*r) for r in await db.execute(stmt)]


async def get_file(db: AsyncSession, agreement_id: UUID, file_id: UUID) -> FileRow | None:
    stmt = (
        select(*_FILE_COLUMNS)
        .join(_Uploader, _Uploader.id == AgreementFile.uploaded_by)
        .where(AgreementFile.agreement_id == agreement_id, AgreementFile.id == file_id)
    )
    row = (await db.execute(stmt)).one_or_none()
    return FileRow(*row) if row else None


async def next_version(db: AsyncSession, agreement_id: UUID, kind: str) -> int:
    stmt = select(func.coalesce(func.max(AgreementFile.version_no), 0) + 1).where(
        AgreementFile.agreement_id == agreement_id, AgreementFile.kind == kind
    )
    version: int = (await db.execute(stmt)).scalar_one()
    return version


async def insert_file(db: AsyncSession, values: dict[str, Any]) -> None:
    await db.execute(insert(AgreementFile).values(**values))


async def set_scan_status(db: AsyncSession, file_id: UUID, status: str) -> bool:
    """Record a scan result once; False when another request recorded it first."""
    rows = await db.execute(
        update(AgreementFile)
        .where(AgreementFile.id == file_id, AgreementFile.scan_status == "pending")
        .values(scan_status=status)
        .returning(AgreementFile.id)
    )
    return rows.first() is not None


# --- Events -------------------------------------------------------------------------------------

_Actor = aliased(User)


async def insert_event(
    db: AsyncSession,
    *,
    agency_id: UUID,
    agreement_id: UUID,
    actor_user_id: UUID | None,
    action: str,
    file_id: UUID | None = None,
    signer_id: UUID | None = None,
    reason: str | None = None,
) -> None:
    await db.execute(
        insert(AgreementEvent).values(
            agency_id=agency_id,
            agreement_id=agreement_id,
            actor_user_id=actor_user_id,
            action=action,
            file_id=file_id,
            signer_id=signer_id,
            reason=reason,
        )
    )


async def list_events(db: AsyncSession, agreement_id: UUID) -> list[EventRow]:
    stmt = (
        select(
            AgreementEvent.id,
            AgreementEvent.action,
            AgreementEvent.actor_user_id,
            AgreementEvent.file_id,
            AgreementEvent.signer_id,
            AgreementEvent.reason,
            AgreementEvent.created_at,
            _Actor.full_name,
            _Actor.erased_at.is_not(None),
        )
        .outerjoin(_Actor, _Actor.id == AgreementEvent.actor_user_id)
        .where(AgreementEvent.agreement_id == agreement_id)
        .order_by(AgreementEvent.created_at, AgreementEvent.id)
    )
    return [EventRow(*r) for r in await db.execute(stmt)]


async def signer_ids_of_user(db: AsyncSession, agreement_id: UUID, user_id: UUID) -> set[UUID]:
    """Every signer row (current or removed) of the agreement that is this person."""
    stmt = select(AgreementSigner.id).where(
        AgreementSigner.agreement_id == agreement_id, AgreementSigner.user_id == user_id
    )
    return set((await db.execute(stmt)).scalars())


# --- Lists --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AgreementListRow:
    id: UUID
    tenancy_id: UUID
    property_id: UUID
    property_address: str
    status: str
    title: str | None
    signing_deadline: date | None
    landlord_approval_required: bool
    landlord_approved_at: datetime | None
    created_at: datetime
    updated_at: datetime
    current_scan_status: str | None  # of the latest unsigned version


async def list_agreements(
    db: AsyncSession,
    *,
    visible: Select[tuple[UUID]] | None,
    property_id: UUID | None,
    statuses: tuple[str, ...] | None,
    include_closed: bool,
    limit: int,
    after: tuple[datetime, UUID] | None,
) -> list[AgreementListRow]:
    """Oldest change first, so the agreement waiting longest leads the list."""
    stmt = (
        select(
            Agreement.id,
            Agreement.tenancy_id,
            Tenancy.property_id,
            property_address_expr(),
            Agreement.status,
            Agreement.title,
            Agreement.signing_deadline,
            Agreement.landlord_approval_required,
            Agreement.landlord_approved_at,
            Agreement.created_at,
            Agreement.updated_at,
            select(AgreementFile.scan_status)
            .where(AgreementFile.agreement_id == Agreement.id, AgreementFile.kind == "unsigned")
            .order_by(AgreementFile.version_no.desc())
            .limit(1)
            .scalar_subquery(),
        )
        .join(Tenancy, Tenancy.id == Agreement.tenancy_id)
        .join(Property, Property.id == Tenancy.property_id)
        .order_by(Agreement.updated_at, Agreement.id)
        .limit(limit)
    )
    if visible is not None:
        stmt = stmt.where(Agreement.id.in_(visible))
    if property_id is not None:
        stmt = stmt.where(Tenancy.property_id == property_id)
    if statuses is not None:
        stmt = stmt.where(Agreement.status.in_(statuses))
    elif not include_closed:
        stmt = stmt.where(Agreement.status.not_in(CLOSED_STATUSES))
    if after is not None:
        stmt = stmt.where(
            or_(
                Agreement.updated_at > after[0],
                and_(Agreement.updated_at == after[0], Agreement.id > after[1]),
            )
        )
    return [AgreementListRow(*r) for r in await db.execute(stmt)]


async def status_counts(db: AsyncSession) -> dict[str, int]:
    """Open agreements per status, plus `awaiting_approval`: uploaded drafts that still need
    the landlord's approval (counted out of agency_draft_uploaded)."""
    rows = await db.execute(
        select(Agreement.status, func.count())
        .where(Agreement.status.not_in(CLOSED_STATUSES))
        .group_by(Agreement.status)
    )
    counts = {r[0]: int(r[1]) for r in rows}
    waiting = await db.execute(
        select(func.count()).where(
            Agreement.status == "agency_draft_uploaded",
            Agreement.landlord_approval_required.is_(True),
            Agreement.landlord_approved_at.is_(None),
        )
    )
    counts["awaiting_approval"] = int(waiting.scalar_one())
    return counts


async def my_open_signers(db: AsyncSession, user_id: UUID) -> dict[UUID, str]:
    """agreement id -> signer status for the caller's current signer rows."""
    stmt = select(AgreementSigner.agreement_id, AgreementSigner.status).where(
        AgreementSigner.user_id == user_id, AgreementSigner.removed_at.is_(None)
    )
    return {r[0]: r[1] for r in await db.execute(stmt)}
