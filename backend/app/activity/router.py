from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends

from app.activity import service
from app.activity.schemas import ActivityOut, Category
from app.auth.deps import Ctx, get_ctx
from app.core.pagination import Page

DEFAULT_LIMIT = 20
MAX_LIMIT = 50

# No permission of its own (spec D3): each source is filtered by its own view permission and
# resolver, so any member gets exactly what their record pages show.
router = APIRouter(prefix="/api/v1", tags=["activity"])


@router.get("/activity", response_model=Page[ActivityOut])
async def list_activity(
    property_id: UUID | None = None,
    tenancy_id: UUID | None = None,
    category: Category | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = DEFAULT_LIMIT,
    cursor: str | None = None,
    ctx: Ctx = Depends(get_ctx),
) -> Page[ActivityOut]:
    return await service.list_activity(
        ctx,
        property_id=property_id,
        tenancy_id=tenancy_id,
        category=category,
        date_from=date_from,
        date_to=date_to,
        limit=max(1, min(MAX_LIMIT, limit)),
        cursor=cursor,
    )
