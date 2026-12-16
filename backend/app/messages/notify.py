"""Message notifications (spec 7a, sections 9.2 and D11 to D13).

Every participant who can see the conversation, except the sender, gets an in-app
`message.received` entry. Email goes only when the conversation turns from read to unread for
that recipient (D13), and on the managing side of an agency only to staff who created the
conversation or wrote in it before (section 9.2); in a self-managed workspace the owners are
the only managing side and are always emailed. Emails name the sender's role, never a person,
and never contain the message text (D12).
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import User
from app.auth.deps import Ctx
from app.core.display import display_name
from app.core.errors import NotFound
from app.messages import repository as repo
from app.messages.models import Conversation, ConversationRead, Message
from app.messages.schemas import DeliveryLineOut
from app.messages.service import role_label
from app.notifications.models import Notification, NotificationLog
from app.notifications.service import PendingEmail, notify, register_composer
from app.properties.address import property_address_expr
from app.properties.models import Property

TYPE = "message.received"
CATEGORY = "messages"
TARGET = "conversation"


async def _quiet_recipients(
    db: AsyncSession, conversation_id: UUID, message_id: UUID, users: list[UUID]
) -> set[UUID]:
    """Recipients with no earlier unread message from someone else: for them the new message
    turns the conversation from read to unread (D13). Read inside the sending transaction."""
    if not users:
        return set()
    read_at = (
        select(ConversationRead.last_read_at)
        .where(
            ConversationRead.conversation_id == conversation_id,
            ConversationRead.user_id == User.id,
        )
        .correlate(User)
        .scalar_subquery()
    )
    earlier_unread = (
        select(Message.id)
        .where(
            Message.conversation_id == conversation_id,
            Message.id != message_id,
            Message.sender_user_id != User.id,
            Message.created_at > func.coalesce(read_at, repo.NEVER),
        )
        .correlate(User)
        .exists()
    )
    rows = await db.execute(select(User.id).where(User.id.in_(users), ~earlier_unread))
    return set(rows.scalars())


async def _staff_in_conversation(
    db: AsyncSession, conversation_id: UUID, created_by: UUID, staff: list[UUID]
) -> set[UUID]:
    """Staff who created the conversation or have written in it."""
    writers = await db.execute(
        select(Message.sender_user_id)
        .where(Message.conversation_id == conversation_id, Message.sender_user_id.in_(staff))
        .distinct()
    )
    involved = set(writers.scalars())
    if created_by in staff:
        involved.add(created_by)
    return involved


async def notify_message(
    ctx: Ctx, row: repo.ConversationRow, message_id: UUID
) -> list[PendingEmail]:
    """Inside the sending transaction: in-app entries for every other participant, and the
    email jobs allowed by D13 and the managing-side rule. The caller commits, then delivers."""
    managers = await repo.manager_ids(ctx.db, ctx.agency_id)
    members = await repo.member_ids(ctx.db, row)
    recipients = [u for u in dict.fromkeys([*managers, *members]) if u != ctx.user_id]
    if ctx.agency_kind == "self_managed":
        eligible = set(recipients)
    else:
        involved = await _staff_in_conversation(ctx.db, row.id, row.created_by, managers)
        eligible = {u for u in recipients if u not in managers or u in involved}
    quiet = await _quiet_recipients(ctx.db, row.id, message_id, list(eligible))
    staff = await repo.staff_ids(ctx.db, ctx.agency_id, {ctx.user_id})
    role = role_label(ctx, row.kind, ctx.user_id, staff).lower()
    return await notify(ctx, recipients, TYPE, CATEGORY, TARGET, row.id, email_to=quiet, role=role)


async def compose_message_email(
    db: AsyncSession, job: PendingEmail, app_url: str
) -> tuple[str, str] | None:
    """Subject and plain text (spec 9.2), or None when the conversation is gone or purged."""
    found = (
        await db.execute(
            select(property_address_expr(), Conversation.subject, Conversation.purged_at)
            .join(Property, Property.id == Conversation.property_id)
            .where(Conversation.id == job.target_id)
        )
    ).one_or_none()
    if found is None or found[2] is not None:
        return None
    address, subject, _ = found
    role = job.extra.get("role") or "agent"
    text = (
        f"You have a new message from the {role} about {address}.\n\n"
        f"Subject: {subject}\n\n"
        f"Sign in to read it: {app_url}/messages/{job.target_id}\n"
    )
    return f"New message about {address}", text


register_composer(TYPE, compose_message_email)


async def deliveries(
    ctx: Ctx, row: repo.ConversationRow, message_id: UUID
) -> list[DeliveryLineOut]:
    """Per-recipient lines for one message (D11), for the managing side: who was told in-app,
    and what happened to the email. Never an address. The entries of a message are those
    written in its transaction (same `created_at`)."""
    sent_at: datetime | None = (
        await ctx.db.execute(
            select(Message.created_at).where(
                Message.id == message_id, Message.conversation_id == row.id
            )
        )
    ).scalar_one_or_none()
    if sent_at is None:
        raise NotFound("message not found")
    rows = (
        await ctx.db.execute(
            select(
                Notification.recipient_user_id,
                User.full_name,
                User.erased_at.is_not(None),
                NotificationLog.status,
                func.coalesce(NotificationLog.created_at, Notification.created_at),
            )
            .join(User, User.id == Notification.recipient_user_id)
            .outerjoin(NotificationLog, NotificationLog.notification_id == Notification.id)
            .where(
                Notification.type == TYPE,
                Notification.target_type == TARGET,
                Notification.target_id == row.id,
                Notification.created_at == sent_at,
            )
            .order_by(User.full_name, Notification.recipient_user_id)
        )
    ).all()
    staff = await repo.staff_ids(ctx.db, ctx.agency_id, {r[0] for r in rows})
    return [
        DeliveryLineOut(
            recipient_role=role_label(ctx, row.kind, r[0], staff),
            recipient_name=display_name(r[1], erased=r[2]),
            channel="email" if r[3] is not None else "in_app",
            status=r[3] or "in_app_only",
            at=r[4],
        )
        for r in rows
    ]
