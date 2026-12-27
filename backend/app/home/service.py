"""What needs doing, for the Home page."""

from app.auth.deps import Ctx
from app.home.schemas import HomeTasksOut


async def home_tasks(ctx: Ctx) -> HomeTasksOut:
    return HomeTasksOut(items=[], more=0)
