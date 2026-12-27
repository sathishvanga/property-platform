from fastapi import APIRouter, Depends

from app.auth.deps import Ctx, get_ctx
from app.home import service
from app.home.schemas import HomeTasksOut

# No permission: any member. Each kind of task checks the permission of its own module.
router = APIRouter(prefix="/api/v1/home", tags=["home"])


@router.get("/tasks", response_model=HomeTasksOut)
async def home_tasks(ctx: Ctx = Depends(get_ctx)) -> HomeTasksOut:
    return await service.home_tasks(ctx)
