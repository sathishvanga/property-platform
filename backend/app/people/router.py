from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.auth.deps import Ctx, require
from app.people import erasure, service
from app.people.schemas import EraseIn, PersonOut

router = APIRouter(prefix="/api/v1/people", tags=["people"])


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
