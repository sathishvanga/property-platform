from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.auth.deps import Ctx, require
from app.core.documents import DocumentStore, attachment_header, get_documents
from app.core.pagination import DEFAULT_LIMIT, Page, clamp_limit
from app.core.ratelimit import rate_limit
from app.core.scanning import Scanner
from app.evidence.schemas import EvidencePresignIn, EvidencePresignOut
from app.rent import deductions, deposits, exports, reminder_settings, service, statements
from app.rent.schemas import (
    AdjustmentIn,
    DeductionIn,
    DeductionOut,
    DepositFilesIn,
    DepositIn,
    DepositOut,
    PaymentIn,
    ReceiptOut,
    ReminderPauseIn,
    ReminderSettingsIn,
    ReminderSettingsOut,
    RentAccountOut,
    RentEntryOut,
    RentFilter,
    RentRowOut,
    RentSetupIn,
    RentSummaryOut,
    ReverseIn,
    StatementLandlordOut,
    StatementOut,
)
from app.viewings.rules import london_today

router = APIRouter(prefix="/api/v1", tags=["rent"])
_view = require("rent.view")
_manage = require("rent.manage")
_statements = require("rent.statements")  # D7: statements, the landlord list and exports
# Per-IP limit on writes, as for the other record writes.
WRITE_LIMIT = [Depends(rate_limit("rent-write", "rate_limit_auth_per_minute"))]
# Exports have a bucket of their own, so downloading does not use up the write limit (D19).
EXPORT_LIMIT = [Depends(rate_limit("rent-export", "rate_limit_auth_per_minute"))]
CSV_RESPONSE: dict[int | str, dict[str, object]] = {
    200: {"description": "A CSV file", "content": {"text/csv": {"schema": {"type": "string"}}}}
}


def _csv(content: bytes, filename: str) -> Response:
    return Response(
        content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": attachment_header(filename), "Cache-Control": "no-store"},
    )


@router.get("/rent", response_model=Page[RentRowOut])
async def list_rent(
    filter: RentFilter = "all",
    property_id: UUID | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(_manage),
) -> Page[RentRowOut]:
    return await service.list_rent(
        ctx, filter_=filter, property_id=property_id, limit=clamp_limit(limit), cursor=cursor
    )


@router.get("/rent/summary", response_model=RentSummaryOut)
async def rent_summary(ctx: Ctx = Depends(_manage)) -> RentSummaryOut:
    return await service.summary(ctx)


@router.get("/tenancies/{tenancy_id}/rent", response_model=RentAccountOut)
async def get_rent(tenancy_id: UUID, ctx: Ctx = Depends(_view)) -> RentAccountOut:
    return await service.get_account(ctx, tenancy_id)


@router.put("/tenancies/{tenancy_id}/rent", response_model=RentAccountOut, dependencies=WRITE_LIMIT)
async def set_up_rent(
    tenancy_id: UUID, body: RentSetupIn, ctx: Ctx = Depends(_manage)
) -> RentAccountOut:
    await service.set_up(ctx, tenancy_id, body)
    out = await service.get_account(ctx, tenancy_id)
    await ctx.db.commit()
    return out


@router.get("/tenancies/{tenancy_id}/rent/entries", response_model=Page[RentEntryOut])
async def list_entries(
    tenancy_id: UUID,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(_view),
) -> Page[RentEntryOut]:
    return await service.list_entries(ctx, tenancy_id, limit=clamp_limit(limit), cursor=cursor)


@router.post(
    "/tenancies/{tenancy_id}/rent/payments",
    response_model=RentEntryOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def record_payment(
    tenancy_id: UUID, body: PaymentIn, ctx: Ctx = Depends(_manage)
) -> RentEntryOut:
    entry_id = await service.record_payment(ctx, tenancy_id, body)
    out = await service.entry_out(ctx, entry_id)
    await ctx.db.commit()
    return out


@router.post(
    "/tenancies/{tenancy_id}/rent/adjustments",
    response_model=RentEntryOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def record_adjustment(
    tenancy_id: UUID, body: AdjustmentIn, ctx: Ctx = Depends(_manage)
) -> RentEntryOut:
    entry_id = await service.record_adjustment(ctx, tenancy_id, body)
    out = await service.entry_out(ctx, entry_id)
    await ctx.db.commit()
    return out


@router.post(
    "/rent/entries/{entry_id}/reverse", response_model=RentEntryOut, dependencies=WRITE_LIMIT
)
async def reverse_entry(
    entry_id: UUID, body: ReverseIn, ctx: Ctx = Depends(_manage)
) -> RentEntryOut:
    await service.reverse(ctx, entry_id, body)
    out = await service.entry_out(ctx, entry_id)
    await ctx.db.commit()
    return out


@router.get("/rent/receipts/{entry_id}", response_model=ReceiptOut)
async def get_receipt(entry_id: UUID, ctx: Ctx = Depends(_view)) -> ReceiptOut:
    return await service.receipt(ctx, entry_id)


# ---- Reminders (spec 6b) ------------------------------------------------------------------


@router.get("/rent/reminder-settings", response_model=ReminderSettingsOut)
async def get_reminder_settings(ctx: Ctx = Depends(_manage)) -> ReminderSettingsOut:
    return await reminder_settings.get_settings(ctx)


@router.put("/rent/reminder-settings", response_model=ReminderSettingsOut, dependencies=WRITE_LIMIT)
async def save_reminder_settings(
    body: ReminderSettingsIn, ctx: Ctx = Depends(_manage)
) -> ReminderSettingsOut:
    out = await reminder_settings.save_settings(ctx, body)
    await ctx.db.commit()
    return out


@router.put(
    "/tenancies/{tenancy_id}/rent/reminders",
    response_model=RentAccountOut,
    dependencies=WRITE_LIMIT,
)
async def pause_reminders(
    tenancy_id: UUID, body: ReminderPauseIn, ctx: Ctx = Depends(_manage)
) -> RentAccountOut:
    await reminder_settings.set_pause(ctx, tenancy_id, body)
    out = await service.get_account(ctx, tenancy_id)
    await ctx.db.commit()
    return out


# ---- Deposits (spec 6c, 6.1) ----------------------------------------------------------------


def _files(request: Request) -> tuple[DocumentStore, Scanner] | None:
    """Pending scan results are read again when the document store is configured."""
    if request.app.state.settings.documents_bucket:
        return request.app.state.documents, request.app.state.scanner
    return None


@router.get("/tenancies/{tenancy_id}/deposit", response_model=DepositOut)
async def get_deposit(tenancy_id: UUID, request: Request, ctx: Ctx = Depends(_view)) -> DepositOut:
    files = _files(request)
    out = await deposits.get(ctx, tenancy_id, files)
    if files is not None:
        await ctx.db.commit()  # scan results read meanwhile
    return out


@router.put("/tenancies/{tenancy_id}/deposit", response_model=DepositOut, dependencies=WRITE_LIMIT)
async def save_deposit(
    tenancy_id: UUID, body: DepositIn, request: Request, ctx: Ctx = Depends(_manage)
) -> DepositOut:
    await deposits.save(ctx, tenancy_id, body)
    out = await deposits.get(ctx, tenancy_id, _files(request))
    await ctx.db.commit()
    return out


@router.post(
    "/tenancies/{tenancy_id}/deposit/files/presign",
    response_model=EvidencePresignOut,
    dependencies=WRITE_LIMIT,
)
async def presign_deposit_file(
    tenancy_id: UUID,
    body: EvidencePresignIn,
    request: Request,
    store: DocumentStore = Depends(get_documents),
    ctx: Ctx = Depends(_manage),
) -> EvidencePresignOut:
    return await deposits.presign(ctx, request, store, tenancy_id, body)


@router.post(
    "/tenancies/{tenancy_id}/deposit/files", response_model=DepositOut, dependencies=WRITE_LIMIT
)
async def attach_deposit_files(
    tenancy_id: UUID, body: DepositFilesIn, request: Request, ctx: Ctx = Depends(_manage)
) -> DepositOut:
    await deposits.attach(ctx, request, tenancy_id, body.file_ids)
    out = await deposits.get(ctx, tenancy_id, _files(request))
    await ctx.db.commit()
    return out


# ---- Deductions (spec 6c, 6.2) ---------------------------------------------------------------


@router.post(
    "/properties/{property_id}/rent-deductions",
    response_model=DeductionOut,
    status_code=201,
    dependencies=WRITE_LIMIT,
)
async def record_deduction(
    property_id: UUID, body: DeductionIn, ctx: Ctx = Depends(_manage)
) -> DeductionOut:
    deduction_id = await deductions.record(ctx, property_id, body)
    out = await deductions.deduction_out(ctx, deduction_id)
    await ctx.db.commit()
    return out


@router.post(
    "/rent-deductions/{deduction_id}/reverse",
    response_model=DeductionOut,
    dependencies=WRITE_LIMIT,
)
async def reverse_deduction(
    deduction_id: UUID, body: ReverseIn, ctx: Ctx = Depends(_manage)
) -> DeductionOut:
    await deductions.reverse(ctx, deduction_id, body)
    out = await deductions.deduction_out(ctx, deduction_id)
    await ctx.db.commit()
    return out


# ---- Landlord statements (spec 6c, 6.2) ------------------------------------------------------


@router.get("/rent/landlords", response_model=list[StatementLandlordOut])
async def list_landlords(ctx: Ctx = Depends(_statements)) -> list[StatementLandlordOut]:
    return await statements.landlords(ctx)


@router.get("/rent/statements/{landlord_id}", response_model=StatementOut)
async def get_statement(
    landlord_id: UUID,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    ctx: Ctx = Depends(_statements),
) -> StatementOut:
    start, end = statements.period(from_, to, london_today())
    return await statements.build(ctx, landlord_id, start, end)


# ---- Exports (spec 6c, 6.3) ------------------------------------------------------------------


@router.get(
    "/rent/statements/{landlord_id}/export",
    response_class=Response,
    responses=CSV_RESPONSE,
    dependencies=EXPORT_LIMIT,
)
async def export_statement(
    landlord_id: UUID,
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    ctx: Ctx = Depends(_statements),
) -> Response:
    content, name = await exports.statement(ctx, landlord_id, from_=from_, to=to)
    await ctx.db.commit()
    return _csv(content, name)


@router.get(
    "/rent/exports/charges",
    response_class=Response,
    responses=CSV_RESPONSE,
    dependencies=EXPORT_LIMIT,
)
async def export_charges(
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    property_id: UUID | None = None,
    ctx: Ctx = Depends(_statements),
) -> Response:
    content, name = await exports.charges(ctx, from_=from_, to=to, property_id=property_id)
    await ctx.db.commit()
    return _csv(content, name)


@router.get(
    "/rent/exports/payments",
    response_class=Response,
    responses=CSV_RESPONSE,
    dependencies=EXPORT_LIMIT,
)
async def export_payments(
    from_: Annotated[date | None, Query(alias="from")] = None,
    to: date | None = None,
    property_id: UUID | None = None,
    ctx: Ctx = Depends(_statements),
) -> Response:
    content, name = await exports.payments(ctx, from_=from_, to=to, property_id=property_id)
    await ctx.db.commit()
    return _csv(content, name)


@router.get(
    "/rent/exports/arrears",
    response_class=Response,
    responses=CSV_RESPONSE,
    dependencies=EXPORT_LIMIT,
)
async def export_arrears(
    on: date | None = None,
    property_id: UUID | None = None,
    ctx: Ctx = Depends(_statements),
) -> Response:
    content, name = await exports.arrears(ctx, on=on, property_id=property_id)
    await ctx.db.commit()
    return _csv(content, name)
