"""Invite rules (spec 12, D18 to D27): how long an invite lasts, how its state is shown, how
many a workspace may send and who may act on which row. An invite is a pending membership
with `invite_sent_at`; there is no invite table and no token."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.account_email import send_account_emails
from app.core.email import EmailSender
from app.core.errors import Conflict, Forbidden

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.access.repository import MembershipRow
    from app.auth.deps import Ctx
    from app.core.config import Settings

TEAM_ROLES = frozenset({"agency_admin", "agency_staff"})
PEOPLE_ROLES = frozenset({"landlord", "tenant"})
# The three groups of People (spec 12, D16) and the roles each one lists.
GROUP_ROLES = {
    "team": ["agency_admin", "agency_staff"],
    "landlords": ["landlord"],
    "tenants": ["tenant"],
}
DAILY_CAP_MESSAGE = (
    "Your workspace has invited or added the most people allowed in one day. " "Try again tomorrow."
)
ON_TEAM_MESSAGE = "This person is already on the team. Change their role instead."
# An invite into a suspended workspace waits (coordinator's ruling, spec 12, D45): sign-in
# skips it and Accept answers with this.
SUSPENDED_INVITE_MESSAGE = (
    "This workspace is suspended, so the invite cannot be accepted yet. "
    "You can accept it once the workspace is reinstated."
)
# Audit actions that count toward the daily cap: one invite email when their metadata says
# `sent: true`, and for `member.invite` also a person added with no email (`added: true`).
SENT_ACTIONS = ("member.invite", "member.resend_invite", "member.restore")

# Also the answer for an id of another workspace, so it says nothing about what exists there.
GONE_MESSAGE = "This invite or access is no longer there. It may have been cancelled or removed."
_QUEUE = "invite_emails"


@dataclass(frozen=True)
class InviteRules:
    """The three invite settings, carried on the request context."""

    valid_days: int = 7
    daily_cap: int = 200
    resend_gap_minutes: int = 10


def too_soon_message(minutes: int) -> str:
    return f"An invite was sent to this person in the last {minutes} minutes."


def invite_state(
    status: str, invite_sent_at: datetime | None, *, now: datetime, valid_days: int
) -> str:
    """One of not_invited, invited, invite_expired, active, removed (spec 12, section 5.3)."""
    if status != "pending":
        return status
    if invite_sent_at is None:
        return "not_invited"
    return "invited" if now - invite_sent_at < timedelta(days=valid_days) else "invite_expired"


def invite_expires_at(
    status: str, invite_sent_at: datetime | None, valid_days: int
) -> datetime | None:
    if status != "pending" or invite_sent_at is None:
        return None
    return invite_sent_at + timedelta(days=valid_days)


def open_invites(memberships: "Sequence[MembershipRow]", valid_days: int) -> "list[MembershipRow]":
    """The person's invites that have been sent and have not run out: what they can accept
    (spec 12, D21). One into a suspended workspace is among them and waits (D45)."""
    now = datetime.now(UTC)
    return [
        m
        for m in memberships
        if invite_state(m.status, m.invite_sent_at, now=now, valid_days=valid_days) == "invited"
    ]


def sent_recently(invite_sent_at: datetime | None, gap_minutes: int) -> bool:
    return invite_sent_at is not None and datetime.now(UTC) - invite_sent_at < timedelta(
        minutes=gap_minutes
    )


def require_row_permission(ctx: "Ctx", role_key: str, team_permission: str) -> None:
    """Spec 12, D27: who is on the team is an admin matter (`staff.invite`, `staff.remove`);
    landlord and tenant rows need `people.manage`. No other role is handled here."""
    if role_key in TEAM_ROLES:
        allowed = ctx.has(team_permission)
    else:
        allowed = role_key in PEOPLE_ROLES and ctx.has("people.manage")
    if not allowed:
        raise Forbidden("you cannot manage people with this role")


async def check_daily_cap(db: AsyncSession, agency_id: UUID, cap: int, *, sending: int = 1) -> None:
    """Refuse when `sending` more invites or adds would take the workspace past `cap` in 24
    hours (spec 12, D23 and D49). Counted from the audit rows in the caller's scope. Every
    caller holds the workspace lock (`access.service.lock_agency_members`, D50), so requests
    at the same moment cannot pass the cap together."""
    if await invites_sent_today(db, agency_id) + sending > cap:
        raise Conflict(DAILY_CAP_MESSAGE)


async def invites_sent_today(db: AsyncSession, agency_id: UUID) -> int:
    """What the workspace has used of its daily cap in the last 24 hours: every invite email
    it caused (the actions of `SENT_ACTIONS` whose metadata says `sent: true`) and every
    person it added without one (`member.invite` with `added: true`)."""
    sent: int = (
        await db.execute(
            text(
                "SELECT count(*) FROM audit_log WHERE agency_id = :a AND outcome = 'allowed' "
                "AND created_at > now() - interval '24 hours' "
                "AND action IN ('member.invite', 'member.resend_invite', 'member.restore') "
                "AND (metadata->>'sent' = 'true' "
                "OR (action = 'member.invite' AND metadata->>'added' = 'true'))"
            ),
            {"a": agency_id},
        )
    ).scalar_one()
    return sent


def queue_invite_email(db: AsyncSession, email: str) -> None:
    """Remember an address for the platform's invite email; it is sent after the commit."""
    db.info.setdefault(_QUEUE, []).append(email)


async def send_queued_invite_emails(
    db: AsyncSession, sender: EmailSender, settings: "Settings"
) -> tuple[int, int]:
    """Send and empty the queue; (sent, failed). Call it after the commit, never before."""
    return await send_account_emails(
        sender,
        "access.invite",
        db.info.pop(_QUEUE, []),
        settings.app_base_url,
        invite_valid_days=settings.invite_valid_days,
    )
