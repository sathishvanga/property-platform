from dataclasses import replace
from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from app.access import repository as access_repo
from app.access.invites import invite_expires_at, invite_state
from app.access.schemas import InviteState
from app.auth.deps import Ctx
from app.core.config import Settings
from app.core.display import display_email, display_name
from app.core.errors import NotFound
from app.people import repository as repo
from app.people.erasure import erase_blockers, erase_confirm_with, erase_notice
from app.people.listing import since
from app.people.schemas import (
    AccessEventOut,
    AccessOut,
    PersonApplicationOut,
    PersonMembershipOut,
    PersonOut,
    PersonTenancyOut,
)


async def get_person_detail(ctx: Ctx, user_id: UUID, settings: Settings) -> PersonOut:
    if not await repo.is_known_to_agency(ctx.db, ctx.agency_id, user_id):
        raise NotFound("person not found")
    user = await repo.get_user_record(ctx.db, user_id)
    if user is None:  # pragma: no cover - known to the agency implies the row exists
        raise NotFound("person not found")
    erased = user.erased_at is not None
    # Until the person accepts here the workspace reads only what it typed (spec 12, D47):
    # no account name, no phone, and nothing about erasure, whose blockers would say whether
    # the email has an account or belongs to another workspace.
    accepted = await access_repo.person_accepted(ctx.db, ctx.agency_id, user_id)
    if accepted:
        shown = user
        blockers = await erase_blockers(ctx, user)
    else:
        name, email = await access_repo.shown_person(ctx.db, ctx.agency_id, user_id)
        shown = replace(user, full_name=name, email=email, phone=None)
        blockers = []
    access = await repo.access_rows(ctx.db, ctx.agency_id, user_id)
    history = await repo.access_history(ctx.db, ctx.agency_id, [a.id for a in access])
    now, days = datetime.now(UTC), ctx.invite_rules.valid_days
    return PersonOut(
        user_id=user.id,
        full_name=display_name(shown.full_name, erased=erased),
        email=display_email(shown.email, erased=erased),
        phone=None if erased else shown.phone,
        erased=erased,
        memberships=[
            PersonMembershipOut(role_key=role, status=status)
            for role, status in await repo.memberships(ctx.db, ctx.agency_id, user_id)
        ],
        tenancies=[
            PersonTenancyOut(id=t.id, property_address=t.property_address, status=t.status)
            for t in await repo.tenancies(ctx.db, user_id)
        ],
        applications=[
            PersonApplicationOut(id=a.id, property_address=a.property_address, status=a.status)
            for a in await repo.applications(ctx.db, user_id)
        ],
        can_erase=accepted and ctx.has("personal_data.erase") and not blockers,
        erase_blockers=blockers,
        erase_confirm_with=erase_confirm_with(shown),
        erase_notice=await erase_notice(ctx.db, user_id, settings),
        access=[
            AccessOut(
                membership_id=a.id,
                role=a.role,
                state=cast(
                    InviteState, invite_state(a.status, a.invite_sent_at, now=now, valid_days=days)
                ),
                invited_at=a.invite_sent_at if a.status == "pending" else None,
                invite_expires_at=invite_expires_at(a.status, a.invite_sent_at, days),
                since=since(a),
            )
            for a in access
            if not a.replaced
        ],
        history=[
            AccessEventOut(at=e.created_at, action=e.action, role=e.to_role, by_name=e.by_name)
            for e in history
        ],
    )
