"""The shared notification service (spec 7a, section 9.1).

Inside an action's transaction `notify` writes one in-app entry per recipient (never the actor)
and returns the email jobs. After the route's commit `deliver` sends each job through the
`EmailSender`, in a transaction of its own: a recipient who was erased or whose target is gone
is `skipped`, one whose preference for the category is off is `suppressed`, a send that raises
is `failed`. Every attempt is one `notification_log` row with the type and status only (no
address, subject or body). Delivery never raises: the action has already happened.

Modules register a compose function per notification type (`register_composer`); it returns
the subject and plain-text body, or None when the target no longer exists.
"""

import logging
from collections.abc import Awaitable, Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import User
from app.auth.deps import Ctx
from app.core.db import set_db_scope
from app.core.email import Email, EmailSender
from app.notifications.models import Notification, NotificationLog, NotificationPreference

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class PendingEmail:
    """One email to try after the commit. `extra` stays in memory (for example a correction
    reason that only that email shows); it is never stored or logged."""

    notification_id: UUID
    user_id: UUID
    type: str
    category: str
    target_type: str
    target_id: UUID
    extra: Mapping[str, str | None] = field(default_factory=dict)


Composer = Callable[[AsyncSession, PendingEmail, str], Awaitable[tuple[str, str] | None]]
_COMPOSERS: dict[str, Composer] = {}


def register_composer(type_: str, composer: Composer) -> None:
    """Register how emails of `type_` are written. Registering the same function again (a
    module imported twice in tests) is harmless; a different one is a programming error."""
    existing = _COMPOSERS.get(type_)
    if existing is not None and existing is not composer:
        raise ValueError(f"a different composer is already registered for {type_!r}")
    _COMPOSERS[type_] = composer


async def notify(
    ctx: Ctx,
    recipients: Iterable[UUID],
    type_: str,
    category: str,
    target_type: str,
    target_id: UUID,
    *,
    email_to: Collection[UUID] | None = None,
    **extra: str | None,
) -> list[PendingEmail]:
    """Inside the action's transaction: an in-app entry for every distinct recipient except the
    actor. Returns the email jobs, for every recipient or only those in `email_to`."""
    users = list(dict.fromkeys(u for u in recipients if u != ctx.user_id))
    if not users:
        return []
    rows = await ctx.db.execute(
        insert(Notification)
        .values(
            [
                {
                    "agency_id": ctx.agency_id,
                    "recipient_user_id": u,
                    "type": type_,
                    "category": category,
                    "target_type": target_type,
                    "target_id": target_id,
                }
                for u in users
            ]
        )
        .returning(Notification.id, Notification.recipient_user_id)
    )
    return [
        PendingEmail(
            notification_id=notification_id,
            user_id=user_id,
            type=type_,
            category=category,
            target_type=target_type,
            target_id=target_id,
            extra=dict(extra),
        )
        for notification_id, user_id in rows
        if email_to is None or user_id in email_to
    ]


async def email_enabled(db: AsyncSession, user_id: UUID, category: str) -> bool:
    """The recipient's choice for the category; no row means the default (on)."""
    enabled = (
        await db.execute(
            select(NotificationPreference.email_enabled).where(
                NotificationPreference.user_id == user_id,
                NotificationPreference.category == category,
            )
        )
    ).scalar_one_or_none()
    return True if enabled is None else bool(enabled)


async def deliver(ctx: Ctx, sender: EmailSender, app_url: str, pending: list[PendingEmail]) -> None:
    """After the action's commit: send each email and log it straight away, each in a short
    transaction of its own, so one failure never loses the records of emails already sent.
    Never raises: the action has already happened."""
    for job in pending:
        try:
            # The scope is transaction-local: set it again for every row's transaction.
            await set_db_scope(ctx.db, agency_id=ctx.agency_id, user_id=ctx.user_id)
            row = await _deliver_one(ctx, sender, app_url, job)
            await ctx.db.execute(insert(NotificationLog).values(row))
            await ctx.db.commit()
        except Exception as exc:  # noqa: BLE001 - delivery is best effort after the commit
            log.error(
                "notification delivery failed",
                extra={"fields": {"type": job.type, "error_type": type(exc).__name__}},
            )
            await ctx.db.rollback()


async def _deliver_one(
    ctx: Ctx, sender: EmailSender, app_url: str, job: PendingEmail
) -> dict[str, object]:
    base: dict[str, object] = {
        "agency_id": ctx.agency_id,
        "recipient_user_id": job.user_id,
        "type": job.type,
        "notification_id": job.notification_id,
        "channel": "email",
        "provider_message_id": None,
    }
    user = (
        await ctx.db.execute(
            select(User.email, User.erased_at.is_not(None)).where(User.id == job.user_id)
        )
    ).one_or_none()
    composer = _COMPOSERS.get(job.type)
    if user is None or user[1] or composer is None:
        return {**base, "status": "skipped"}
    composed = await composer(ctx.db, job, app_url)
    if composed is None:
        return {**base, "status": "skipped"}
    if not await email_enabled(ctx.db, job.user_id, job.category):
        return {**base, "status": "suppressed"}
    subject, text = composed
    try:
        message_id = await sender.send(
            Email(to=str(user[0]), subject=subject, text=text, type=job.type)
        )
    except Exception as exc:  # noqa: BLE001 - one failed send must not stop the others
        log.warning(
            "notification email failed",
            extra={"fields": {"type": job.type, "error_type": type(exc).__name__}},
        )
        return {**base, "status": "failed"}
    return {**base, "status": "sent", "provider_message_id": message_id}
