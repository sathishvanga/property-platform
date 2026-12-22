from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.access.schemas import InviteState, PeopleGroup
from app.auth.deps import Ctx, require
from app.people import erasure, listing, service
from app.people.schemas import EraseIn, PeoplePageOut, PersonOut

router = APIRouter(prefix="/api/v1/people", tags=["people"])


@router.get("", response_model=PeoplePageOut)
async def list_people(
    group: PeopleGroup,
    q: str | None = Query(None, max_length=100),
    state: InviteState | None = None,
    page: int = Query(1, ge=1, le=10_000),
    ctx: Ctx = Depends(require("people.view")),
) -> PeoplePageOut:
    """Who has access to the active workspace, one group at a time (spec 12, D16). The Team
    group also needs `staff.view`."""
    return await listing.list_people(ctx, group=group, q=q, state=state, page=page)


@router.get("/{user_id}", response_model=PersonOut)
async def get_person(
    user_id: UUID, request: Request, ctx: Ctx = Depends(require("people.view"))
) -> PersonOut:
    return await service.get_person_detail(ctx, user_id, request.app.state.settings)


@router.post("/{user_id}/erase", response_model=PersonOut)
async def erase_person(
    user_id: UUID,
    body: EraseIn,
    request: Request,
    ctx: Ctx = Depends(require("personal_data.erase")),
) -> PersonOut:
    """Commits inside the service (the identity-provider disable runs after the commit)."""
    await erasure.erase_person(
        ctx, request.app.state.idp, user_id=user_id, confirm_name=body.confirm_name
    )
    return await service.get_person_detail(ctx, user_id, request.app.state.settings)
