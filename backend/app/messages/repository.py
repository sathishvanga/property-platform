"""Conversation and message rows (spec 7a, section 5). Every query runs under the agency scope
(row-level security); resolvers narrow further."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Select,
    and_,
    func,
    insert,
    literal_column,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.access.models import Membership, Permission, User, role_permissions
from app.messages.models import Conversation, ConversationRead, Message, MessageAttachment
from app.properties.address import property_address_expr
from app.properties.models import Property, PropertyLandlord
from app.tenancies.models import Tenancy, TenancyTenant

NEVER: ColumnElement[datetime] = literal_column("'-infinity'::timestamptz")


@dataclass(frozen=True)
class ConversationRow:
    id: UUID
    agency_id: UUID
    kind: str
    property_id: UUID
    tenancy_id: UUID | None
    subject: str
    created_by: UUID
    last_message_at: datetime
    purged_at: datetime | None
    created_at: datetime
    address: str
    tenancy_status: str | None
    property_archived: bool
    unread_count: int
    last_sender_id: UUID | None


@dataclass(frozen=True)
class MessageRow:
    id: UUID
    conversation_id: UUID
    sender_user_id: UUID
    sender_name: str
    sender_erased: bool
    body: str
    blanked_at: datetime | None
    created_at: datetime


def read_at_for(user_id: UUID) -> Any:
    return (
        select(ConversationRead.last_read_at)
        .where(
            ConversationRead.conversation_id == Conversation.id,
            ConversationRead.user_id == user_id,
        )
        .correlate_except(ConversationRead)
        .scalar_subquery()
    )


def unread_count_expr(user_id: UUID) -> Any:
    """Messages from other people after the user's last read (all of them if never read)."""
    return (
        select(func.count(Message.id))
        .where(
            Message.conversation_id == Conversation.id,
            Message.sender_user_id != user_id,
            Message.created_at > func.coalesce(read_at_for(user_id), NEVER),
        )
        .correlate_except(Message)
        .scalar_subquery()
    )


def _last_sender_expr() -> Any:
    return (
        select(Message.sender_user_id)
        .where(Message.conversation_id == Conversation.id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(1)
        .correlate_except(Message)
        .scalar_subquery()
    )


def conversation_query(user_id: UUID) -> Select[Any]:
    return (
        select(
            Conversation.id,
            Conversation.agency_id,
            Conversation.kind,
            Conversation.property_id,
            Conversation.tenancy_id,
            Conversation.subject,
            Conversation.created_by,
            Conversation.last_message_at,
            Conversation.purged_at,
            Conversation.created_at,
            property_address_expr(),
            Tenancy.status,
            Property.archived_at.is_not(None),
            unread_count_expr(user_id),
            _last_sender_expr(),
        )
        .join(Property, Property.id == Conversation.property_id)
        .outerjoin(Tenancy, Tenancy.id == Conversation.tenancy_id)
    )


def to_row(r: Any) -> ConversationRow:
    return ConversationRow(*r)


async def get_conversation(
    db: AsyncSession, conversation_id: UUID, user_id: UUID
) -> ConversationRow | None:
    r = (
        await db.execute(conversation_query(user_id).where(Conversation.id == conversation_id))
    ).one_or_none()
    return to_row(r) if r else None


async def lock_status(db: AsyncSession, row: ConversationRow) -> tuple[str | None, bool]:
    """Re-read the tenancy status and the property's archive state under a share lock, so a
    tenancy ended or a property archived in the meantime is seen (spec section 11)."""
    archived = (
        await db.execute(
            select(Property.archived_at.is_not(None))
            .where(Property.id == row.property_id)
            .with_for_update(read=True)
        )
    ).scalar_one()
    status = None
    if row.tenancy_id is not None:
        status = (
            await db.execute(
                select(Tenancy.status)
                .where(Tenancy.id == row.tenancy_id)
                .with_for_update(read=True)
            )
        ).scalar_one()
    return status, bool(archived)


async def insert_conversation(db: AsyncSession, values: dict[str, Any]) -> UUID:
    conversation_id: UUID = (
        await db.execute(
            insert(Conversation)
            .values(**values, last_message_at=func.now())
            .returning(Conversation.id)
        )
    ).scalar_one()
    return conversation_id


async def insert_message(
    db: AsyncSession, *, agency_id: UUID, conversation_id: UUID, sender: UUID, body: str
) -> UUID:
    message_id: UUID = (
        await db.execute(
            insert(Message)
            .values(
                agency_id=agency_id,
                conversation_id=conversation_id,
                sender_user_id=sender,
                body=body,
            )
            .returning(Message.id)
        )
    ).scalar_one()
    await db.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(last_message_at=func.now(), updated_at=func.now())
    )
    return message_id


async def lock_sender(db: AsyncSession, agency_id: UUID, user_id: UUID) -> None:
    """One send at a time per person and workspace, until the commit: the second half of a
    double click waits, then finds what the first one wrote."""
    await db.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"send:{agency_id}:{user_id}", 0)))
    )


async def repeated_conversation(
    db: AsyncSession, values: dict[str, Any], body: str, seconds: int
) -> UUID | None:
    """The conversation this person started on the same record with the same subject and first
    message in the last `seconds`, if any."""
    stmt = (
        select(Conversation.id)
        .join(
            Message,
            and_(
                Message.conversation_id == Conversation.id,
                Message.created_at == Conversation.created_at,  # written with it
            ),
        )
        .where(
            Conversation.created_at > func.now() - timedelta(seconds=seconds),
            Conversation.purged_at.is_(None),
            Conversation.kind == values["kind"],
            Conversation.property_id == values["property_id"],
            Conversation.tenancy_id.is_not_distinct_from(values["tenancy_id"]),
            Conversation.subject == values["subject"],
            Conversation.created_by == values["created_by"],
            Message.body == body,
        )
        .order_by(Conversation.created_at)
        .limit(1)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def repeated_message(
    db: AsyncSession,
    conversation_id: UUID,
    sender: UUID,
    body: str,
    attachment_ids: set[UUID],
    seconds: int,
) -> UUID | None:
    """The same message by the same person, with the same files, in the last `seconds`."""
    stmt = (
        select(Message.id)
        .where(
            Message.conversation_id == conversation_id,
            Message.sender_user_id == sender,
            Message.body == body,
            Message.created_at > func.now() - timedelta(seconds=seconds),
        )
        .order_by(Message.created_at.desc())
    )
    for message_id in (await db.execute(stmt)).scalars().all():
        files = await db.execute(
            select(MessageAttachment.id).where(MessageAttachment.message_id == message_id)
        )
        if set(files.scalars()) == attachment_ids:
            return message_id
    return None


async def mark_read(
    db: AsyncSession, *, agency_id: UUID, conversation_id: UUID, user_id: UUID
) -> None:
    await db.execute(
        pg_insert(ConversationRead)
        .values(
            agency_id=agency_id,
            conversation_id=conversation_id,
            user_id=user_id,
            last_read_at=func.now(),
        )
        .on_conflict_do_update(
            index_elements=["conversation_id", "user_id"],
            set_={"last_read_at": func.now()},
        )
    )


def _message_query() -> Select[Any]:
    return select(
        Message.id,
        Message.conversation_id,
        Message.sender_user_id,
        User.full_name,
        User.erased_at.is_not(None),
        Message.body,
        Message.blanked_at,
        Message.created_at,
    ).join(User, User.id == Message.sender_user_id)


async def list_messages(
    db: AsyncSession,
    conversation_id: UUID,
    *,
    before: tuple[datetime, UUID] | None,
    limit: int,
) -> list[MessageRow]:
    """Newest first, `limit` + 1 rows (the extra one says there is more)."""
    stmt = _message_query().where(Message.conversation_id == conversation_id)
    if before is not None:
        at, id_ = before
        stmt = stmt.where(
            or_(Message.created_at < at, and_(Message.created_at == at, Message.id < id_))
        )
    stmt = stmt.order_by(Message.created_at.desc(), Message.id.desc()).limit(limit + 1)
    return [MessageRow(*r) for r in await db.execute(stmt)]


async def get_message(
    db: AsyncSession, conversation_id: UUID, message_id: UUID
) -> MessageRow | None:
    r = (
        await db.execute(
            _message_query().where(
                Message.conversation_id == conversation_id, Message.id == message_id
            )
        )
    ).one_or_none()
    return MessageRow(*r) if r else None


def _managing_roles() -> Select[tuple[int]]:
    return (
        select(role_permissions.c.role_id)
        .join(Permission, Permission.id == role_permissions.c.permission_id)
        .where(Permission.key == "messages.manage")
    )


async def staff_ids(db: AsyncSession, agency_id: UUID, user_ids: set[UUID]) -> set[UUID]:
    """Of `user_ids`, those who hold or held a managing-side role in the workspace (any
    membership status, so a former staff member is still labelled as the agent)."""
    if not user_ids:
        return set()
    rows = await db.execute(
        select(Membership.user_id).where(
            Membership.agency_id == agency_id,
            Membership.user_id.in_(user_ids),
            Membership.role_id.in_(_managing_roles()),
        )
    )
    return set(rows.scalars())


def _active_with(permission: str, agency_id: UUID) -> Select[tuple[UUID]]:
    """Users with an active membership in the agency whose role holds `permission`."""
    return (
        select(Membership.user_id)
        .join(role_permissions, role_permissions.c.role_id == Membership.role_id)
        .join(Permission, Permission.id == role_permissions.c.permission_id)
        .where(
            Membership.agency_id == agency_id,
            Membership.status == "active",
            Permission.key == permission,
        )
    )


async def manager_ids(db: AsyncSession, agency_id: UUID) -> list[UUID]:
    """The managing side: every active holder of `messages.manage` in the workspace."""
    rows = await db.execute(
        _active_with("messages.manage", agency_id)
        .where(Membership.user_id.in_(select(User.id).where(User.erased_at.is_(None))))
        .distinct()
    )
    return list(rows.scalars())


async def member_ids(db: AsyncSession, row: ConversationRow) -> list[UUID]:
    """The other audience (spec D1): the tenants of the tenancy, or the landlords of the
    property, who can use messages in this workspace."""
    people: Select[tuple[UUID | None]] | Select[tuple[UUID]]
    if row.kind == "tenancy":
        people = select(TenancyTenant.user_id).where(
            TenancyTenant.tenancy_id == row.tenancy_id, TenancyTenant.user_id.is_not(None)
        )
    else:
        people = select(PropertyLandlord.user_id).where(
            PropertyLandlord.property_id == row.property_id
        )
    rows = await db.execute(
        select(User.id).where(
            User.id.in_(people),
            User.id.in_(_active_with("messages.use", row.agency_id)),
            User.erased_at.is_(None),
        )
    )
    return list(rows.scalars())


async def is_tenant_of(db: AsyncSession, tenancy_id: UUID, user_id: UUID) -> bool:
    found = (
        await db.execute(
            select(TenancyTenant.id).where(
                TenancyTenant.tenancy_id == tenancy_id, TenancyTenant.user_id == user_id
            )
        )
    ).first()
    return found is not None


async def tenancy_for_conversation(db: AsyncSession, tenancy_id: UUID) -> tuple[UUID, str] | None:
    """(property id, status) of a tenancy, locked for share."""
    r = (
        await db.execute(
            select(Tenancy.property_id, Tenancy.status)
            .where(Tenancy.id == tenancy_id)
            .with_for_update(read=True)
        )
    ).one_or_none()
    return (r[0], r[1]) if r else None


async def property_archived(db: AsyncSession, property_id: UUID) -> bool | None:
    r = (
        await db.execute(
            select(Property.archived_at.is_not(None))
            .where(Property.id == property_id)
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    return None if r is None else bool(r)
