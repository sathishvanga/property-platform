"""Agreements: who may see and do what (spec section 5), the read side and the lifecycle hooks
used by tenancies. The workflow actions are in `workflow.py`, files in `uploads.py`."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.access.resources import require_resource, visible_ids
from app.access.service import audit
from app.agreements import repository as repo
from app.agreements.models import CLOSED_STATUSES, RELEASED_STATUSES
from app.agreements.schemas import (
    AgreementEventOut,
    AgreementFileOut,
    AgreementListItem,
    AgreementOut,
    AgreementSignerOut,
    AgreementSummaryOut,
    LandlordChoiceOut,
)
from app.auth.deps import Ctx
from app.core.display import display_name
from app.core.errors import BadRequest, NotFound
from app.core.pagination import Page, decode_cursor, encode_cursor
from app.properties import repository as property_repo
from app.tenancies import repository as tenancy_repo

KIND = "agreement"
# Actions every viewer of the agreement sees; anything else a tenant sees only when it is
# their own (their signer record or their own action), spec 9.
SHARED_EVENTS = frozenset({"upload_unsigned", "release", "complete", "cancel"})


@dataclass(frozen=True)
class View:
    """What the caller may see and do on one agreement."""

    manage: bool  # agreements.manage: the agency (or the owner of the workspace)
    landlord: bool  # a landlord of the property
    approver: bool  # agreements.approve and a landlord of the property
    can_sign: bool  # agreements.sign
    user_id: UUID

    @property
    def full(self) -> bool:
        """Sees every file, signer detail and reason."""
        return self.manage or self.landlord


async def view_for(ctx: Ctx, row: repo.AgreementRow) -> View:
    landlord = await property_repo.is_landlord_of(ctx.db, row.property_id, ctx.user_id)
    return View(
        manage=ctx.has("agreements.manage"),
        landlord=landlord,
        approver=landlord and ctx.has("agreements.approve"),
        can_sign=ctx.has("agreements.sign"),
        user_id=ctx.user_id,
    )


def released(row: repo.AgreementRow) -> bool:
    return row.status in RELEASED_STATUSES or row.status == "completed"


def waiting_for_landlord(row: repo.AgreementRow | repo.AgreementListRow) -> bool:
    return (
        row.status == "agency_draft_uploaded"
        and row.landlord_approval_required
        and row.landlord_approved_at is None
    )


def ready_to_release(status: str, waiting: bool, scan_status: str | None) -> bool:
    """The uploaded draft is clean and needs no (or has its) landlord approval: the agency can
    send it to the tenants."""
    return status == "agency_draft_uploaded" and not waiting and scan_status == "clean"


def current_unsigned(files: list[repo.FileRow]) -> repo.FileRow | None:
    unsigned = [f for f in files if f.kind == "unsigned"]
    return max(unsigned, key=lambda f: f.version_no) if unsigned else None


def rejected(f: repo.FileRow) -> bool:
    return f.scan_status in ("infected", "failed")


def signer_name(s: repo.SignerRow) -> str:
    if s.party == "other":
        return s.label or ""
    if s.user_id is None:
        return display_name(s.invite_name, erased=s.invite_name == "")
    return display_name(s.user_name, erased=s.user_erased)


def file_visible(
    view: View, row: repo.AgreementRow, f: repo.FileRow, own_signers: set[UUID]
) -> bool:
    if view.full:
        return True
    if f.kind == "unsigned":
        return released(row)
    if f.kind == "signed" and f.signer_id in own_signers:
        return True
    # The executed copy, once completed: whichever file it is (an executed upload, or an
    # accepted signed copy of any signer).
    return row.status == "completed" and f.id == row.executed_file_id


def can_download(
    view: View, row: repo.AgreementRow, f: repo.FileRow, own_signers: set[UUID]
) -> bool:
    """Section 5's download rules; only clean, unpurged files are ever served (section 7)."""
    if f.purged_at is not None or f.scan_status != "clean":
        return False
    if view.manage:
        return True
    if row.status == "cancelled":
        return False
    if f.kind == "unsigned":
        return released(row) or (view.approver and row.landlord_approval_required)
    if f.kind == "signed" and (view.landlord or f.signer_id in own_signers):
        return True
    return row.status == "completed" and f.id == row.executed_file_id


def signer_can_upload(view: View, row: repo.AgreementRow, s: repo.SignerRow) -> bool:
    if row.status not in RELEASED_STATUSES or s.status == "accepted":
        return False
    return view.manage or (s.user_id == view.user_id and view.can_sign)


def all_accepted(signers: list[repo.SignerRow]) -> bool:
    return bool(signers) and all(s.status == "accepted" for s in signers)


def _file_out(
    view: View, row: repo.AgreementRow, f: repo.FileRow, current: UUID | None, own: set[UUID]
) -> AgreementFileOut:
    return AgreementFileOut(
        id=f.id,
        kind=f.kind,
        version_no=f.version_no,
        version_label=f.version_label,
        display_filename=f.display_filename if f.purged_at is None else "",
        content_type=f.content_type,
        size_bytes=f.size_bytes,
        scan_status=f.scan_status,
        created_at=f.created_at,
        uploaded_by_name=display_name(f.uploader_name, erased=f.uploader_erased),
        signer_id=f.signer_id,
        on_behalf=f.uploaded_on_behalf_of_signer_id is not None,
        on_behalf_reason=f.on_behalf_reason if view.full else None,
        signed_against_file_id=f.signed_against_file_id,
        is_current=f.id == current,
        purged=f.purged_at is not None,
        can_download=can_download(view, row, f, own),
    )


async def build_out(ctx: Ctx, row: repo.AgreementRow) -> AgreementOut:
    view = await view_for(ctx, row)
    signers = await repo.list_signers(ctx.db, row.id)
    files = await repo.list_files(ctx.db, row.id)
    own = await repo.signer_ids_of_user(ctx.db, row.id, ctx.user_id)
    current = current_unsigned(files)
    scan_status = current.scan_status if current else None
    clean_current = scan_status == "clean"
    ready = ready_to_release(row.status, waiting_for_landlord(row), scan_status)
    is_open = row.status not in CLOSED_STATUSES
    by_file = {f.id: f for f in files}
    review = row.status in ("under_agency_review", "awaiting_other_signature")

    def signer_out(s: repo.SignerRow) -> AgreementSignerOut:
        mine = s.user_id == ctx.user_id
        file = by_file.get(s.current_file_id) if s.current_file_id else None
        return AgreementSignerOut(
            id=s.id,
            party=s.party,
            name=signer_name(s),
            has_account=s.user_id is not None,
            is_me=mine,
            status=s.status,
            correction_reason=s.correction_reason if view.full or mine else None,
            current_file_id=s.current_file_id if view.full or mine else None,
            accepted_at=s.accepted_at,
            can_upload=signer_can_upload(view, row, s),
            can_accept=view.manage
            and review
            and s.status == "received"
            and file is not None
            and file.scan_status == "clean",
            can_request_correction=view.manage and review and s.status == "received",
        )

    landlords = await property_repo.list_landlords(ctx.db, row.property_id) if view.manage else []
    return AgreementOut(
        id=row.id,
        tenancy_id=row.tenancy_id,
        property_id=row.property_id,
        property_address=row.property_address,
        tenancy_status=row.tenancy_status,
        status=row.status,
        title=row.title,
        document_type=row.document_type,
        jurisdiction=row.jurisdiction,
        signing_deadline=row.signing_deadline,
        landlord_approval_required=row.landlord_approval_required,
        landlord_approved_at=row.landlord_approved_at,
        waiting_for_landlord=waiting_for_landlord(row),
        ready_to_release=ready,
        file_rejected=not released(row) and current is not None and rejected(current),
        released_at=row.released_at,
        completed_at=row.completed_at,
        executed_file_id=row.executed_file_id if released(row) or view.full else None,
        cancelled_at=row.cancelled_at,
        cancel_reason=row.cancel_reason if view.full else None,
        files_purged=row.files_purged_at is not None,
        created_at=row.created_at,
        signers=[signer_out(s) for s in signers],
        files=[
            _file_out(view, row, f, current.id if current else None, own)
            for f in files
            if file_visible(view, row, f, own)
        ],
        can_upload_unsigned=view.manage and is_open,
        can_approve=view.approver and waiting_for_landlord(row) and clean_current,
        can_release=view.manage and ready,
        can_start_review=view.manage and row.status == "signed_document_received",
        can_complete=view.manage and review and all_accepted(signers),
        can_cancel=view.manage and is_open,
        landlord_choices=[
            LandlordChoiceOut(user_id=lo.user_id, name=display_name(lo.full_name, erased=lo.erased))
            for lo in landlords
            if not lo.erased
        ],
    )


async def visible_row(ctx: Ctx, agreement_id: UUID) -> repo.AgreementRow:
    await require_resource(ctx, KIND, agreement_id)
    row = await repo.get_agreement(ctx.db, agreement_id)
    if row is None:  # pragma: no cover - the resolver just saw it in this transaction
        raise NotFound(f"{KIND} not found")
    return row


async def locked_row(ctx: Ctx, agreement_id: UUID) -> repo.AgreementRow:
    """Resolver check, then lock the property, the tenancy and the agreement (always in that
    order, spec section 3)."""
    await require_resource(ctx, KIND, agreement_id)
    ids = await repo.tenancy_of(ctx.db, agreement_id)
    if ids is None:  # pragma: no cover - the resolver just saw it
        raise NotFound(f"{KIND} not found")
    tenancy_id, property_id = ids
    await property_repo.lock_property(ctx.db, property_id)
    await tenancy_repo.get_tenancy(ctx.db, tenancy_id, for_update=True)
    row = await repo.get_agreement(ctx.db, agreement_id, for_update=True)
    if row is None:  # pragma: no cover - agreements are never deleted while visible
        raise NotFound(f"{KIND} not found")
    return row


async def get_detail(ctx: Ctx, agreement_id: UUID) -> AgreementOut:
    return await build_out(ctx, await visible_row(ctx, agreement_id))


async def get_for_tenancy(ctx: Ctx, tenancy_id: UUID) -> AgreementOut:
    """The tenancy's open agreement, or its latest cancelled one. The tenancy must be visible
    as an agreement record: unknown, other people's and agreement-less tenancies are 404."""
    agreement_id = await repo.latest_for_tenancy(ctx.db, tenancy_id)
    if agreement_id is None:
        raise NotFound(f"{KIND} not found")
    return await get_detail(ctx, agreement_id)


async def list_events(ctx: Ctx, agreement_id: UUID) -> list[AgreementEventOut]:
    row = await visible_row(ctx, agreement_id)
    view = await view_for(ctx, row)
    own = await repo.signer_ids_of_user(ctx.db, agreement_id, ctx.user_id)
    events = await repo.list_events(ctx.db, agreement_id)
    return [
        AgreementEventOut(
            id=e.id,
            action=e.action,
            actor_name=display_name(e.actor_name, erased=e.actor_erased)
            if e.actor_user_id
            else None,
            file_id=e.file_id,
            signer_id=e.signer_id,
            # A signer sees the reason a correction was asked for; never staff's on-behalf
            # reason (note 21: managers and landlords only).
            reason=e.reason
            if view.full or (e.signer_id in own and e.action == "request_correction")
            else None,
            created_at=e.created_at,
        )
        for e in events
        if view.full
        or e.action in SHARED_EVENTS
        or e.actor_user_id == ctx.user_id
        or e.signer_id in own
    ]


def _cursor(cursor: str | None) -> tuple[datetime, UUID] | None:
    if not cursor:
        return None
    ts, id_ = decode_cursor(cursor)
    try:
        return ts, UUID(id_)
    except ValueError as exc:
        raise BadRequest("invalid cursor") from exc


def _action_needed(
    ctx: Ctx, r: repo.AgreementListRow, mine: dict[UUID, str], landlord_of: set[UUID]
) -> bool:
    waiting = waiting_for_landlord(r)
    file_rejected = r.current_scan_status in ("infected", "failed")
    if waiting and file_rejected:  # nothing to approve: the agency uploads a new version
        return ctx.has("agreements.manage")
    if ctx.has("agreements.manage") and (
        r.status in ("awaiting_agency_upload", "signed_document_received", "under_agency_review")
        or (r.status == "agency_draft_uploaded" and not waiting)
    ):
        return True
    if waiting and ctx.has("agreements.approve") and r.property_id in landlord_of:
        return True
    return r.status in RELEASED_STATUSES and mine.get(r.id) in ("awaiting", "correction_requested")


async def list_agreements(
    ctx: Ctx,
    *,
    property_id: UUID | None,
    status: str | None,
    include_closed: bool,
    limit: int,
    cursor: str | None,
    action_needed: bool = False,
) -> Page[AgreementListItem]:
    mine = await repo.my_open_signers(ctx.db, ctx.user_id)
    after = _cursor(cursor)
    # With action_needed the rule depends on the caller (their signer records and the landlords of
    # each property), so it is evaluated here and the pages are walked until enough rows match.
    batch = limit + 1 if not action_needed else max(limit + 1, 100)
    kept: list[tuple[repo.AgreementListRow, bool]] = []
    exhausted = False
    while len(kept) <= limit and not exhausted:
        rows = await repo.list_agreements(
            ctx.db,
            visible=visible_ids(ctx, KIND),
            property_id=property_id,
            statuses=(status,) if status else None,
            include_closed=include_closed,
            limit=batch,
            after=after,
        )
        exhausted = len(rows) < batch
        landlord_of = {
            r.property_id
            for r in rows
            if await property_repo.is_landlord_of(ctx.db, r.property_id, ctx.user_id)
        }
        for r in rows:
            needed = _action_needed(ctx, r, mine, landlord_of)
            if needed or not action_needed:
                kept.append((r, needed))
            if len(kept) > limit:
                break
        if rows:
            after = (rows[-1].updated_at, rows[-1].id)
    more = len(kept) > limit
    kept = kept[:limit]
    next_cursor = encode_cursor(kept[-1][0].updated_at, str(kept[-1][0].id)) if more else None
    items = [
        AgreementListItem(
            id=r.id,
            tenancy_id=r.tenancy_id,
            property_id=r.property_id,
            property_address=r.property_address,
            status=r.status,
            title=r.title,
            signing_deadline=r.signing_deadline,
            waiting_for_landlord=waiting_for_landlord(r),
            ready_to_release=ready_to_release(
                r.status, waiting_for_landlord(r), r.current_scan_status
            ),
            file_rejected=r.status == "agency_draft_uploaded"
            and r.current_scan_status in ("infected", "failed"),
            action_needed=needed,
            updated_at=r.updated_at,
        )
        for r, needed in kept
    ]
    return Page[AgreementListItem](items=items, next_cursor=next_cursor)


async def get_summary(ctx: Ctx) -> AgreementSummaryOut:
    counts = await repo.status_counts(ctx.db)
    waiting = counts["awaiting_approval"]
    return AgreementSummaryOut(
        awaiting_upload=counts.get("awaiting_agency_upload", 0),
        awaiting_approval=waiting,
        ready_to_release=counts.get("agency_draft_uploaded", 0) - waiting,
        awaiting_signature=counts.get("awaiting_tenant_signature", 0),
        ready_for_review=counts.get("signed_document_received", 0),
        under_review=counts.get("under_agency_review", 0) + counts.get("correction_requested", 0),
        awaiting_other_signature=counts.get("awaiting_other_signature", 0),
    )


# --- Lifecycle hooks used by tenancies --------------------------------------------------------


async def create_for_tenancy(
    ctx: Ctx, *, tenancy_id: UUID, jurisdiction: str, approval_authority: str
) -> UUID:
    """Every draft tenancy gets one agreement, awaiting the agency's upload (spec section 2).
    Landlord approval is required, and fixed now, when the landlord decides for the property
    in an agency; never in a self-managed workspace."""
    required = ctx.agency_kind == "agency" and approval_authority == "landlord"
    agreement_id = await repo.insert_agreement(
        ctx.db,
        agency_id=ctx.agency_id,
        tenancy_id=tenancy_id,
        jurisdiction=jurisdiction,
        approval_required=required,
    )
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action="agreement.create",
        outcome="allowed",
        target_type=KIND,
        target_id=str(agreement_id),
        metadata={"tenancy_id": str(tenancy_id), "landlord_approval_required": required},
    )
    return agreement_id
