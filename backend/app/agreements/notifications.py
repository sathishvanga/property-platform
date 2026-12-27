"""Agreement notices (spec section 6) on the shared notification service (spec 7a, D15).

Actions collect `Notice`s inside their transaction; the route turns them into in-app entries
before its commit (`notify_notices`) and the shared service sends the emails after it, so an
email never goes out for a change that was rolled back, and a failed send never undoes one. The
email wording is unchanged; delivery now respects the `agreements` preference."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.agreements import repository as repo
from app.agreements.service import current_unsigned
from app.auth.deps import Ctx
from app.notifications.centre import DOCUMENTS_LINK, MY_AGREEMENTS_LINK
from app.notifications.service import PendingEmail, notify, register_composer
from app.properties import repository as property_repo

EMAIL_TYPES = (
    "agreement.approval_needed",
    "agreement.released",
    "agreement.signed_received",
    "agreement.correction_requested",
    "agreement.completed",
)
# Sent only to landlords and the managing side.
MANAGING_TYPES = ("agreement.approval_needed", "agreement.signed_received")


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


def compose(
    notice: Notice,
    row: repo.AgreementRow,
    version: int | None,
    app_url: str,
    *,
    on_tenancy_page: bool = False,
) -> tuple[str, str]:
    """Subject and plain-text body. Names of other people are never included. The managing side
    and landlords open the tenancy's documents, tenants their own agreement page."""
    path = DOCUMENTS_LINK.format(id=row.tenancy_id) if on_tenancy_page else MY_AGREEMENTS_LINK
    link = f"{app_url}{path}"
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


async def notify_notices(ctx: Ctx, notices: list[Notice]) -> list[PendingEmail]:
    """Inside the action's transaction: one in-app entry per notice (never for the actor, spec
    7a D15) and the email jobs for the shared service to send after the commit."""
    groups: dict[tuple[str, UUID, str | None], list[UUID]] = {}
    for n in notices:
        groups.setdefault((n.type, n.agreement_id, n.reason), []).append(n.user_id)
    pending: list[PendingEmail] = []
    for (type_, agreement_id, reason), users in groups.items():
        pending += await notify(
            ctx, users, type_, "agreements", "agreement", agreement_id, reason=reason
        )
    return pending


async def compose_email(
    db: AsyncSession, job: PendingEmail, app_url: str
) -> tuple[str, str] | None:
    """The agreement email for one job (wording unchanged from sub-project 4), or None when the
    agreement no longer exists."""
    row = await repo.get_agreement(db, job.target_id)
    if row is None:
        return None
    current = current_unsigned(await repo.list_files(db, row.id))
    notice = Notice(job.user_id, job.type, row.id, job.extra.get("reason"))
    on_tenancy_page = job.type in MANAGING_TYPES or await property_repo.is_landlord_of(
        db, row.property_id, job.user_id
    )
    version = current.version_no if current else None
    return compose(notice, row, version, app_url, on_tenancy_page=on_tenancy_page)


for _type in EMAIL_TYPES:
    register_composer(_type, compose_email)
