"""The agreement workflow (spec sections 3 and 6). Every action runs in the request's
transaction with the property, tenancy and agreement locked (in that order) and returns the
emails to send after the commit."""

from uuid import UUID

from sqlalchemy import func

from app.access.service import audit
from app.agreements import repository as repo
from app.agreements.models import CLOSED_STATUSES
from app.agreements.notifications import Notice, landlord_notices, signer_notices
from app.agreements.schemas import CancelIn, CompleteIn, CorrectionIn, ReleaseIn
from app.agreements.service import (
    KIND,
    all_accepted,
    create_for_tenancy,
    current_unsigned,
    locked_row,
    rejected,
    view_for,
    waiting_for_landlord,
)
from app.auth.deps import Ctx
from app.core.errors import Conflict, NotFound
from app.properties import repository as property_repo
from app.tenancies import repository as tenancy_repo
from app.viewings.rules import invalid

REVIEW_STATUSES = ("under_agency_review", "awaiting_other_signature")
CLOSED = "This agreement is closed"
REJECTED = (
    "The agreement file was rejected by the security check. A new version needs to be uploaded."
)


async def _audit(ctx: Ctx, action: str, agreement_id: UUID, **metadata: object) -> None:
    """Ids and statuses only: never names, file names or free text (spec section 4)."""
    await audit(
        ctx.db,
        agency_id=ctx.agency_id,
        actor_user_id=ctx.user_id,
        action=action,
        outcome="allowed",
        target_type=KIND,
        target_id=str(agreement_id),
        metadata=dict(metadata) or None,
    )


async def _event(
    ctx: Ctx,
    agreement_id: UUID,
    action: str,
    *,
    file_id: UUID | None = None,
    signer_id: UUID | None = None,
    reason: str | None = None,
) -> None:
    await repo.insert_event(
        ctx.db,
        agency_id=ctx.agency_id,
        agreement_id=agreement_id,
        actor_user_id=ctx.user_id,
        action=action,
        file_id=file_id,
        signer_id=signer_id,
        reason=reason,
    )


async def _set_status(ctx: Ctx, row: repo.AgreementRow, status: str, **values: object) -> None:
    await repo.update_agreement(ctx.db, row.id, {"status": status, **values})


def _require_clean(current: repo.FileRow | None) -> repo.FileRow:
    if current is not None and rejected(current):
        raise Conflict(REJECTED)
    if current is None or current.scan_status != "clean":
        raise Conflict("The agreement file is still being checked")
    return current


async def approve(ctx: Ctx, agreement_id: UUID) -> list[Notice]:
    """The landlord of the property approves the uploaded version (where required)."""
    row = await locked_row(ctx, agreement_id)
    view = await view_for(ctx, row)
    if not view.approver:
        raise NotFound(f"{KIND} not found")
    if not waiting_for_landlord(row):
        raise Conflict("This agreement is not waiting for your approval")
    current = current_unsigned(await repo.list_files(ctx.db, agreement_id))
    current = _require_clean(current)
    await repo.update_agreement(
        ctx.db,
        agreement_id,
        {"landlord_approved_at": func.now(), "landlord_approved_by": ctx.user_id},
    )
    await _event(ctx, agreement_id, "landlord_approve", file_id=current.id)
    await _audit(ctx, "agreement.landlord_approve", agreement_id, file_id=str(current.id))
    return []


async def release(ctx: Ctx, agreement_id: UUID, body: ReleaseIn) -> list[Notice]:
    """Create the signers (every tenant, plus the chosen landlords and other parties) and send
    the agreement for signature."""
    row = await locked_row(ctx, agreement_id)
    if row.status != "agency_draft_uploaded":
        raise Conflict("Only an uploaded agreement that is not yet released can be released")
    if waiting_for_landlord(row):
        raise Conflict("The landlord must approve this agreement before it is released")
    current = current_unsigned(await repo.list_files(ctx.db, agreement_id))
    current = _require_clean(current)
    tenants = await tenancy_repo.list_tenants(ctx.db, row.tenancy_id)
    if not tenants:
        raise Conflict("Add the tenants to the tenancy before releasing the agreement")
    landlord_ids = {
        lo.user_id for lo in await property_repo.list_landlords(ctx.db, row.property_id)
    }
    chosen = list(dict.fromkeys(body.landlord_user_ids))
    if set(chosen) - landlord_ids:
        raise invalid("landlord_user_ids", "Choose landlords of this property", None)
    others = [p for p in body.other_parties if p]
    if any(len(p) > 120 for p in others):
        raise invalid("other_parties", "Each name must be 120 characters or fewer", None)
    await repo.remove_signers(ctx.db, agreement_id)
    for t in tenants:
        await repo.insert_signer(
            ctx.db,
            {
                "agency_id": ctx.agency_id,
                "agreement_id": agreement_id,
                "party": "tenant",
                "tenancy_tenant_id": t.id,
                "user_id": t.user_id,
            },
        )
    for user_id in chosen:
        await repo.insert_signer(
            ctx.db,
            {
                "agency_id": ctx.agency_id,
                "agreement_id": agreement_id,
                "party": "landlord",
                "user_id": user_id,
            },
        )
    for label in others:
        await repo.insert_signer(
            ctx.db,
            {
                "agency_id": ctx.agency_id,
                "agreement_id": agreement_id,
                "party": "other",
                "label": label,
            },
        )
    await _set_status(
        ctx, row, "awaiting_tenant_signature", released_at=func.now(), released_by=ctx.user_id
    )
    await _event(ctx, agreement_id, "release", file_id=current.id)
    await _audit(
        ctx,
        "agreement.release",
        agreement_id,
        file_id=str(current.id),
        tenant_signers=len(tenants),
        landlord_signers=len(chosen),
        other_signers=len(others),
    )
    signers = await repo.list_signers(ctx.db, agreement_id)
    return signer_notices(signers, row, "agreement.released", tenants_only=False)


async def after_signed_upload(ctx: Ctx, row: repo.AgreementRow) -> list[Notice]:
    """When every tenant signer has a current upload, the agreement is
    signed_document_received and the agency is told (spec 6, step 6)."""
    if row.status not in ("awaiting_tenant_signature", "correction_requested"):
        return []
    signers = await repo.list_signers(ctx.db, row.id)
    tenants = [s for s in signers if s.party == "tenant"]
    if not tenants or any(s.status not in ("received", "accepted") for s in tenants):
        return []
    await _set_status(ctx, row, "signed_document_received")
    await _audit(
        ctx, "agreement.status", row.id, from_status=row.status, to="signed_document_received"
    )
    return [Notice(row.released_by, "agreement.signed_received", row.id)] if row.released_by else []


async def start_review(ctx: Ctx, agreement_id: UUID) -> list[Notice]:
    row = await locked_row(ctx, agreement_id)
    if row.status != "signed_document_received":
        raise Conflict("Review can start once every tenant has uploaded a signed copy")
    await _set_status(ctx, row, "under_agency_review")
    await _event(ctx, agreement_id, "start_review")
    await _audit(ctx, "agreement.start_review", agreement_id)
    return []


async def _signer(ctx: Ctx, agreement_id: UUID, signer_id: UUID) -> repo.SignerRow:
    signer = next(
        (s for s in await repo.list_signers(ctx.db, agreement_id) if s.id == signer_id), None
    )
    if signer is None:
        raise NotFound("signer not found")
    return signer


async def _after_review_step(ctx: Ctx, row: repo.AgreementRow) -> None:
    """All tenant copies accepted and someone else still to sign: awaiting_other_signature."""
    signers = await repo.list_signers(ctx.db, row.id)
    tenants = [s for s in signers if s.party == "tenant"]
    others = [s for s in signers if s.party != "tenant"]
    if (
        row.status == "under_agency_review"
        and all_accepted(tenants)
        and others
        and not all_accepted(others)
    ):
        await _set_status(ctx, row, "awaiting_other_signature")
        await _audit(
            ctx, "agreement.status", row.id, from_status=row.status, to="awaiting_other_signature"
        )


async def accept(ctx: Ctx, agreement_id: UUID, signer_id: UUID) -> list[Notice]:
    row = await locked_row(ctx, agreement_id)
    signer = await _signer(ctx, agreement_id, signer_id)
    if row.status not in REVIEW_STATUSES:
        raise Conflict("Start the review before accepting signed copies")
    if signer.status != "received" or signer.current_file_id is None:
        raise Conflict("Only a received signed copy can be accepted")
    f = await repo.get_file(ctx.db, agreement_id, signer.current_file_id)
    if f is None or f.scan_status != "clean":
        raise Conflict("This file could not be accepted")
    await repo.update_signer(
        ctx.db,
        signer_id,
        {"status": "accepted", "accepted_at": func.now(), "accepted_by": ctx.user_id},
    )
    await _event(ctx, agreement_id, "accept", file_id=f.id, signer_id=signer_id)
    await _audit(ctx, "agreement.accept", agreement_id, signer_id=str(signer_id), file_id=str(f.id))
    await _after_review_step(ctx, row)
    return []


async def request_correction(
    ctx: Ctx, agreement_id: UUID, signer_id: UUID, body: CorrectionIn
) -> list[Notice]:
    row = await locked_row(ctx, agreement_id)
    signer = await _signer(ctx, agreement_id, signer_id)
    if row.status not in REVIEW_STATUSES:
        raise Conflict("Start the review before asking for a correction")
    if signer.status != "received":
        raise Conflict("Only a received signed copy can be sent back for correction")
    await repo.update_signer(
        ctx.db, signer_id, {"status": "correction_requested", "correction_reason": body.reason}
    )
    await _event(
        ctx,
        agreement_id,
        "request_correction",
        file_id=signer.current_file_id,
        signer_id=signer_id,
        reason=body.reason,
    )
    await _audit(ctx, "agreement.request_correction", agreement_id, signer_id=str(signer_id))
    if signer.party == "tenant":
        await _set_status(ctx, row, "correction_requested")
    if signer.user_id is None:
        return []
    return [Notice(signer.user_id, "agreement.correction_requested", agreement_id, body.reason)]


async def complete(ctx: Ctx, agreement_id: UUID, body: CompleteIn) -> list[Notice]:
    """Mark the executed copy: an uploaded executed file, or an accepted signed copy."""
    row = await locked_row(ctx, agreement_id)
    if row.status not in REVIEW_STATUSES:
        raise Conflict("An agreement can be completed once every signed copy is accepted")
    signers = await repo.list_signers(ctx.db, agreement_id)
    if not all_accepted(signers):
        raise Conflict("Accept every signed copy before completing the agreement")
    f = await repo.get_file(ctx.db, agreement_id, body.executed_file_id)
    accepted_files = {s.current_file_id for s in signers}
    if f is None or not (f.kind == "executed" or f.id in accepted_files):
        raise invalid(
            "executed_file_id", "Choose an uploaded executed copy or an accepted signed copy", None
        )
    if f.scan_status != "clean":
        raise Conflict("This file could not be accepted")
    await _set_status(ctx, row, "completed", completed_at=func.now(), executed_file_id=f.id)
    await _event(ctx, agreement_id, "complete", file_id=f.id)
    await _audit(ctx, "agreement.complete", agreement_id, file_id=str(f.id))
    notices = signer_notices(signers, row, "agreement.completed", tenants_only=False)
    return notices + await landlord_notices(ctx, row, "agreement.completed")


async def cancel(ctx: Ctx, agreement_id: UUID, body: CancelIn) -> list[Notice]:
    """Close the agreement with a reason. While the tenancy is still a draft a fresh agreement
    is opened at once, so the draft can still reach activation with a new document."""
    row = await locked_row(ctx, agreement_id)
    if row.status in CLOSED_STATUSES:
        raise Conflict(CLOSED)
    await close_agreement(ctx, row, body.reason)
    if row.tenancy_status == "draft":
        prop = await property_repo.get_property(ctx.db, row.property_id)
        if prop is None:  # pragma: no cover - the property row is locked above
            raise NotFound("property not found")
        await create_for_tenancy(
            ctx,
            tenancy_id=row.tenancy_id,
            jurisdiction=prop.jurisdiction,
            approval_authority=prop.approval_authority,
        )
    return []


async def close_agreement(ctx: Ctx, row: repo.AgreementRow, reason: str) -> None:
    await _set_status(
        ctx,
        row,
        "cancelled",
        cancelled_at=func.now(),
        cancelled_by=ctx.user_id,
        cancel_reason=reason,
    )
    await _event(ctx, row.id, "cancel", reason=reason)
    await _audit(ctx, "agreement.cancel", row.id, from_status=row.status)
