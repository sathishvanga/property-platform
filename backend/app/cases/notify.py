"""What issue and complaint notifications share (spec 8a, section 9): the read-to-unread email
rule and the emails, which name the reference and the address only (D17)."""

from collections.abc import Collection
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cases.counters import format_reference
from app.notifications.centre import CASE_LINKS, TITLES
from app.notifications.models import Notification
from app.notifications.service import Composer, PendingEmail, register_composer
from app.properties.address import property_address_expr
from app.properties.models import Property


async def with_unread(
    db: AsyncSession, type_: str, target_id: UUID, users: Collection[UUID]
) -> set[UUID]:
    """Of `users`, those who already have an unread entry of this type for this target: they
    are told in-app again but not emailed again (the 7a D13 read-to-unread rule). Read before
    the new entries are written."""
    if not users:
        return set()
    rows = await db.execute(
        select(Notification.recipient_user_id).where(
            Notification.type == type_,
            Notification.target_id == target_id,
            Notification.read_at.is_(None),
            Notification.recipient_user_id.in_(list(users)),
        )
    )
    return set(rows.scalars())


def case_composer(kind: str, model: Any) -> Composer:
    """Subject = the in-app title; body: the title, the new status for a status change (it is
    the update itself), and the link (spec 9.2). None when the record is gone or purged."""

    async def compose(db: AsyncSession, job: PendingEmail, app_url: str) -> tuple[str, str] | None:
        found = (
            await db.execute(
                select(property_address_expr(), model.reference_no, model.purged_at)
                .join(Property, Property.id == model.property_id)
                .where(model.id == job.target_id)
            )
        ).one_or_none()
        if found is None or found[2] is not None:
            return None
        address, number, _ = found
        title = TITLES[job.type].format(address=address, reference=format_reference(kind, number))
        status = job.extra.get("status")
        now = f"It is now: {status}.\n\n" if status else ""
        link = CASE_LINKS[kind].format(id=job.target_id)
        return title, f"{title}.\n\n{now}Sign in to see it: {app_url}{link}\n"

    return compose


def register_case_composers(kind: str, model: Any, types: Collection[str]) -> None:
    composer = case_composer(kind, model)
    for type_ in types:
        register_composer(type_, composer)
