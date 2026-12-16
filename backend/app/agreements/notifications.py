"""Agreement emails (spec section 6) and the notification log (section 4).

Actions collect `Notice`s inside their transaction; the route delivers them after its commit,
so an email never goes out for a change that was rolled back, and a failed send never undoes
one. Each attempt is logged with its type and status only: no address, subject or body."""

import logging
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import insert, select

from app.access.models import User
from app.agreements import repository as repo
from app.agreements.service import current_unsigned
from app.auth.deps import Ctx
from app.core.db import set_db_scope
from app.core.email import Email, EmailSender
from app.notifications.models import NotificationLog
from app.properties import repository as property_repo

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Notice:
    user_id: UUID
    type: str
    agreement_id: UUID
    reason: str | None = None  # the correction reason, for that email only


async def landlord_notices(ctx: Ctx, row: repo.AgreementRow, type_: str) -> list[Notice]:
    landlords = await property_repo.list_landlords(ctx.db, row.property_id)
    return [Notice(lo.user_id, type_, row.id) for lo in landlords if not lo.erased]


def signer_notices(
    signers: list[repo.SignerRow], row: repo.AgreementRow, type_: str, *, tenants_only: bool
) -> list[Notice]:
    return [
        Notice(s.user_id, type_, row.id)
        for s in signers
        if s.user_id is not None and (s.party == "tenant" or not tenants_only)
    ]


def _dedupe(notices: list[Notice]) -> list[Notice]:
    seen: set[tuple[UUID, str, UUID]] = set()
    out = []
    for n in notices:
        key = (n.user_id, n.type, n.agreement_id)
        if key not in seen:
            seen.add(key)
            out.append(n)
    return out


def compose(
    notice: Notice, row: repo.AgreementRow, version: int | None, app_url: str
) -> tuple[str, str]:
    """Subject and plain-text body. Names of other people are never included."""
    link = f"{app_url}/agreements"
    doc = f"Document: {row.title or 'Tenancy agreement'}\nVersion: {version or 1}\n"
    place = f"the tenancy at {row.property_address}"
    if notice.type == "agreement.approval_needed":
        return (
            "A tenancy agreement is waiting for your approval",
            f"An agreement for {place} has been uploaded and needs your approval before it is "
            f"sent to the tenants.\n\n{doc}\nSign in to review and approve it: {link}\n",
        )
    if notice.type == "agreement.released":
        deadline = (
            row.signing_deadline.strftime("%d %B %Y") if row.signing_deadline else "No deadline"
        )
        return (
            "Your tenancy agreement is ready to sign",
            f"The agreement for {place} is ready. Download it, sign it the way the agent or "
            f"landlord asked, then upload the signed copy.\n\n{doc}Sign by: {deadline}\n\n"
            "Uploading a signed copy does not complete the agreement: it is checked first.\n\n"
            f"Sign in to download it: {link}\n",
        )
    if notice.type == "agreement.signed_received":
        return (
            "Signed agreement copies are ready to review",
            f"Every tenant has uploaded a signed copy of the agreement for {place}.\n\n{doc}\n"
            f"Sign in to review them: {link}\n",
        )
    if notice.type == "agreement.correction_requested":
        return (
            "Your signed agreement needs a correction",
            f"The signed copy you uploaded for {place} needs a correction:\n\n"
            f"{notice.reason or ''}\n\nPlease upload a new signed copy. Your earlier upload is "
            f"kept.\n\n{doc}\nSign in to upload it: {link}\n",
        )
    return (
        "Your tenancy agreement is complete",
        f"The agreement for {place} is complete. You can download the final signed copy.\n\n"
        f"{doc}\nSign in to download it: {link}\n",
    )


async def deliver(ctx: Ctx, sender: EmailSender, app_url: str, notices: list[Notice]) -> None:
    """After the action's commit: send each email and log it straight away, each in a short
    transaction of its own, so one failure never loses the records of emails already sent.
    Never raises: the action has already happened."""
    for notice in _dedupe(notices):
        try:
            # The scope is transaction-local: set it again for every row's transaction.
            await set_db_scope(ctx.db, agency_id=ctx.agency_id, user_id=ctx.user_id)
            row = await _send_one(ctx, sender, app_url, notice)
            await ctx.db.execute(insert(NotificationLog).values(row))
            await ctx.db.commit()
        except Exception as exc:  # noqa: BLE001 - delivery is best effort after the commit
            log.error(
                "agreement notification delivery failed",
                extra={"fields": {"type": notice.type, "error_type": type(exc).__name__}},
            )
            await ctx.db.rollback()


async def _send_one(
    ctx: Ctx, sender: EmailSender, app_url: str, notice: Notice
) -> dict[str, object]:
    base: dict[str, object] = {
        "agency_id": ctx.agency_id,
        "recipient_user_id": notice.user_id,
        "type": notice.type,
    }
    user = (
        await ctx.db.execute(
            select(User.email, User.erased_at.is_not(None)).where(User.id == notice.user_id)
        )
    ).one_or_none()
    row = await repo.get_agreement(ctx.db, notice.agreement_id)
    if user is None or user[1] or row is None:
        return {**base, "status": "skipped", "provider_message_id": None}
    current = current_unsigned(await repo.list_files(ctx.db, row.id))
    subject, text = compose(notice, row, current.version_no if current else None, app_url)
    try:
        message_id = await sender.send(
            Email(to=str(user[0]), subject=subject, text=text, type=notice.type)
        )
    except Exception as exc:  # noqa: BLE001 - one failed send must not stop the others
        log.warning(
            "agreement email failed",
            extra={"fields": {"type": notice.type, "error_type": type(exc).__name__}},
        )
        return {**base, "status": "failed", "provider_message_id": None}
    return {**base, "status": "sent", "provider_message_id": message_id}
