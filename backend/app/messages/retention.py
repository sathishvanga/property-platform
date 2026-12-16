"""Message and notification retention (spec 7a, section 10.3), run by the daily
`purge-applications` job.

- Tenancy conversations are kept until `message_retention_years` after the tenancy ended, or
  `cancelled_agreement_retention_days` after it was cancelled (matching agreements). Property
  conversations are kept until `message_retention_years` after their last message. A purge
  deletes the attachment objects (only the job's role may delete), blanks every message body,
  the subject and the attachment names, and sets `purged_at`; rows stay so counts and dates
  remain. A storage failure skips that conversation until the next run.
- Attachments never sent (`message_id IS NULL`) are removed after 24 hours.
- In-app entries and email delivery rows older than `notification_retention_days` are deleted.
Idempotent: purged rows are skipped. Audit rows hold ids and counts only.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.access.service import audit
from app.core.db import set_db_scope
from app.core.documents import DocumentStore
from app.messages.models import Conversation, Message, MessageAttachment
from app.notifications.models import Notification, NotificationLog
from app.tenancies.models import Tenancy

log = logging.getLogger(__name__)
UNSENT_HOURS = 24


@dataclass
class MessagePurge:
    conversations: int = 0
    unsent_attachments: int = 0
    notifications: int = 0
    deliveries: int = 0

    def add(self, other: "MessagePurge") -> None:
        self.conversations += other.conversations
        self.unsent_attachments += other.unsent_attachments
        self.notifications += other.notifications
        self.deliveries += other.deliveries


def _years_after(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)


def conversation_kept_until(
    *,
    kind: str,
    tenancy_status: str | None,
    ended_on: date | None,
    cancelled_at: datetime | None,
    last_message_at: datetime,
    years: int,
    cancelled_days: int,
) -> date | None:
    """The last day a conversation is kept, or None while its tenancy runs."""
    if kind == "property":
        return _years_after(last_message_at.date(), years)
    if tenancy_status == "cancelled" and cancelled_at is not None:
        return (cancelled_at + timedelta(days=cancelled_days)).date()
    if tenancy_status == "ended" and ended_on is not None:
        return _years_after(ended_on, years)
    return None


async def _expired(
    db: AsyncSession, *, now: datetime, years: int, cancelled_days: int
) -> list[UUID]:
    today = now.date()
    ended_before = _years_after(today, -years)
    last_before = now.replace(
        year=ended_before.year, month=ended_before.month, day=ended_before.day
    )
    stmt = (
        select(Conversation.id)
        .outerjoin(Tenancy, Tenancy.id == Conversation.tenancy_id)
        .where(
            Conversation.purged_at.is_(None),
            or_(
                and_(Conversation.kind == "property", Conversation.last_message_at < last_before),
                and_(
                    Conversation.kind == "tenancy",
                    Tenancy.status == "ended",
                    Tenancy.ended_on < ended_before,
                ),
                and_(
                    Conversation.kind == "tenancy",
                    Tenancy.status == "cancelled",
                    Tenancy.cancelled_at < now - timedelta(days=cancelled_days),
                ),
            ),
        )
        .order_by(Conversation.id)
    )
    return list((await db.execute(stmt)).scalars())


async def _delete_objects(store: DocumentStore | None, keys: list[str], what: str) -> bool:
    """Delete the objects; False (retry on the next run) when storage fails or is not set up."""
    if not keys:
        return True
    if store is None:
        log.error("message retention needs document storage", extra={"fields": {"what": what}})
        return False
    try:
        for key in keys:
            await store.delete(key)
    except Exception as exc:  # noqa: BLE001 - retried on the next daily run
        log.error(
            "message attachment delete failed",
            extra={"fields": {"what": what, "error_type": type(exc).__name__}},
        )
        return False
    return True


async def _purge_conversation(
    db: AsyncSession, store: DocumentStore | None, agency_id: UUID, conversation_id: UUID
) -> bool:
    keys = list(
        (
            await db.execute(
                select(MessageAttachment.object_key).where(
                    MessageAttachment.conversation_id == conversation_id,
                    MessageAttachment.purged_at.is_(None),
                )
            )
        ).scalars()
    )
    if not await _delete_objects(store, keys, "conversation"):
        return False
    await db.execute(
        update(MessageAttachment)
        .where(
            MessageAttachment.conversation_id == conversation_id,
            MessageAttachment.purged_at.is_(None),
        )
        .values(purged_at=func.now(), display_filename="")
    )
    blanked = (
        await db.execute(
            update(Message)
            .where(Message.conversation_id == conversation_id, Message.blanked_at.is_(None))
            .values(body="", blanked_at=func.now())
            .returning(Message.id)
        )
    ).all()
    await db.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(subject="", purged_at=func.now(), updated_at=func.now())
    )
    await audit(
        db,
        agency_id=agency_id,
        actor_user_id=None,
        action="conversation.purge",
        outcome="allowed",
        target_type="conversation",
        target_id=str(conversation_id),
        metadata={"messages_blanked": len(blanked), "attachments_deleted": len(keys)},
    )
    return True


async def _purge_unsent(db: AsyncSession, store: DocumentStore | None, now: datetime) -> int:
    rows = (
        await db.execute(
            select(MessageAttachment.id, MessageAttachment.object_key).where(
                MessageAttachment.message_id.is_(None),
                MessageAttachment.purged_at.is_(None),
                MessageAttachment.created_at < now - timedelta(hours=UNSENT_HOURS),
            )
        )
    ).all()
    if not rows or not await _delete_objects(store, [r[1] for r in rows], "unsent"):
        return 0
    await db.execute(
        update(MessageAttachment)
        .where(MessageAttachment.id.in_([r[0] for r in rows]))
        .values(purged_at=func.now(), display_filename="")
    )
    return len(rows)


async def purge_agency_messages(
    db: AsyncSession,
    store: DocumentStore | None,
    agency_id: UUID,
    *,
    now: datetime,
    years: int,
    cancelled_days: int,
    notification_days: int,
) -> MessagePurge:
    await set_db_scope(db, agency_id=agency_id)
    result = MessagePurge()
    for conversation_id in await _expired(db, now=now, years=years, cancelled_days=cancelled_days):
        if await _purge_conversation(db, store, agency_id, conversation_id):
            result.conversations += 1
    result.unsent_attachments = await _purge_unsent(db, store, now)
    cutoff = now - timedelta(days=notification_days)
    # Entries and delivery rows age out separately; a delivery row whose entry went first
    # keeps its type and status (the link is set to NULL).
    result.deliveries = len(
        (
            await db.execute(
                delete(NotificationLog)
                .where(NotificationLog.created_at < cutoff)
                .returning(NotificationLog.id)
            )
        ).all()
    )
    result.notifications = len(
        (
            await db.execute(
                delete(Notification)
                .where(Notification.created_at < cutoff)
                .returning(Notification.id)
            )
        ).all()
    )
    if result.unsent_attachments or result.notifications or result.deliveries:
        await audit(
            db,
            agency_id=agency_id,
            actor_user_id=None,
            action="notifications.purge",
            outcome="allowed",
            target_type="agency",
            target_id=str(agency_id),
            metadata={
                "unsent_attachments_deleted": result.unsent_attachments,
                "notifications_deleted": result.notifications,
                "deliveries_deleted": result.deliveries,
            },
        )
    return result


async def purge_messages(
    engine: AsyncEngine,
    store: DocumentStore | None,
    *,
    years: int,
    cancelled_days: int,
    notification_days: int,
    now: datetime | None = None,
) -> MessagePurge:
    """One transaction per agency; returns the totals."""
    moment = now or datetime.now(UTC)
    async with AsyncSession(engine) as db:
        async with db.begin():
            agencies = list((await db.execute(text("SELECT agencies_for_maintenance()"))).scalars())
    total = MessagePurge()
    for agency_id in agencies:
        async with AsyncSession(engine) as db:
            async with db.begin():
                result = await purge_agency_messages(
                    db,
                    store,
                    agency_id,
                    now=moment,
                    years=years,
                    cancelled_days=cancelled_days,
                    notification_days=notification_days,
                )
        total.add(result)
        if result.conversations:
            log.info(
                "retention purged %d conversations for agency %s", result.conversations, agency_id
            )
    return total
