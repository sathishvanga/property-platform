from uuid import UUID

from app.auth.deps import Ctx
from app.core.config import Settings
from app.core.display import display_email, display_name
from app.core.errors import NotFound
from app.people import repository as repo
from app.people.erasure import erase_blockers, erase_confirm_with, erase_notice
from app.people.schemas import (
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
    blockers = await erase_blockers(ctx, user)
    return PersonOut(
        user_id=user.id,
        full_name=display_name(user.full_name, erased=erased),
        email=display_email(user.email, erased=erased),
        phone=None if erased else user.phone,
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
        can_erase=ctx.has("personal_data.erase") and not blockers,
        erase_blockers=blockers,
        erase_confirm_with=erase_confirm_with(user),
        erase_notice=await erase_notice(ctx.db, user_id, settings),
    )
