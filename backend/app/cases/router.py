from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select

from app.access.models import User
from app.auth.deps import Ctx, require
from app.cases.people import active_holders
from app.cases.schemas import HandlerOut
from app.issues.service import refuse

router = APIRouter(prefix="/api/v1", tags=["cases"])


@router.get("/handlers", response_model=list[HandlerOut])
async def list_handlers(
    for_: Literal["issues", "complaints"] = Query(alias="for"),
    ctx: Ctx = Depends(require("issues.manage", "complaints.manage")),
) -> list[HandlerOut]:
    """Managing-side members of the workspace who can handle issues or complaints, by name."""
    permission = f"{for_}.manage"
    if not ctx.has(permission):
        await refuse(ctx, "handlers.list", "handlers", None, "You cannot assign handlers here")
    rows = await ctx.db.execute(
        select(User.id, User.full_name)
        .where(User.id.in_(active_holders(permission, ctx.agency_id)))
        .order_by(User.full_name, User.id)
    )
    return [HandlerOut(user_id=r[0], name=r[1]) for r in rows]
