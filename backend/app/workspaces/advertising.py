"""Whether a workspace may put a listing on the public site (spec 12, D8 to D10)."""

from sqlalchemy import select

from app.access.models import Agency
from app.auth.deps import Ctx
from app.core.errors import Conflict

WAITING_AGENCY = (
    "Your agency is waiting for review before it can advertise. "
    "Your listing is saved as a draft."
)
WAITING_LANDLORD = (
    "The name shown on your listings is waiting for review. Your listing is saved as a draft. "
    "To publish now, change the name back to Private landlord."
)
REFUSED = "This workspace cannot advertise at the moment. Open settings to see why."


class NotAdvertising(Conflict):
    type_ = "advertising-not-switched-on"
    title = "This workspace cannot advertise yet"


async def require_can_advertise(ctx: Ctx) -> None:
    """Refuse unless the caller's workspace can advertise. A suspended workspace never gets
    here: `get_ctx` refuses its writes first."""
    kind, advertising = (
        await ctx.db.execute(
            select(Agency.kind, Agency.advertising_status).where(Agency.id == ctx.agency_id)
        )
    ).one()
    if advertising == "approved":
        return
    if advertising == "refused":
        raise NotAdvertising(REFUSED)
    raise NotAdvertising(WAITING_AGENCY if kind == "agency" else WAITING_LANDLORD)
