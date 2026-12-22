"""Agency sign-up (spec 12, D1 to D7): any signed-in person creates an agency and is its
active admin at once. The row is written by the SECURITY DEFINER function `create_agency`."""

import json

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.access.service import audit
from app.auth.deps import UserCtx
from app.core.db import set_db_scope
from app.core.db_errors import raised_word
from app.core.errors import Conflict
from app.workspaces.schemas import AgencyIn
from app.workspaces.service import WorkspaceCreated, _workspace

DETAIL_FIELDS = (
    "contact_phone",
    "office_address",
    "office_postcode",
    "redress_scheme",
    "redress_number",
    "cmp_state",
    "cmp_scheme",
    "cmp_number",
    "fees_url",
)
AGENCY_LIMIT_MESSAGE = (
    "You have already set up 3 agencies with this account. Contact support if you need another."
)


class AgencyLimit(Conflict):
    type_ = "agency-limit"
    title = "You cannot set up another agency"


async def create_agency(ctx: UserCtx, body: AgencyIn, *, terms_version: str) -> WorkspaceCreated:
    """Does not change the session's active membership (the app switches to it next)."""
    details = {field: getattr(body, field) or "" for field in DETAIL_FIELDS}
    details["contact_email"] = str(body.contact_email).lower()
    try:
        async with ctx.db.begin_nested():
            agency_id, membership_id = (
                await ctx.db.execute(
                    text(
                        "SELECT agency_id, membership_id FROM create_agency(:u, :n, :l, "
                        "CAST(:d AS jsonb), :t)"
                    ),
                    {
                        "u": ctx.user_id,
                        "n": body.name,
                        "l": body.public_label,
                        "d": json.dumps(details),
                        "t": terms_version,
                    },
                )
            ).one()
    except DBAPIError as exc:
        if raised_word(exc) == "agency_limit":
            raise AgencyLimit(AGENCY_LIMIT_MESSAGE) from exc
        raise
    await set_db_scope(ctx.db, agency_id=agency_id, user_id=ctx.user_id)
    await audit(
        ctx.db,
        agency_id=agency_id,
        actor_user_id=ctx.user_id,
        action="agency.create",
        outcome="allowed",
        target_type="agency",
        target_id=str(agency_id),
        metadata={"membership_id": str(membership_id)},
    )
    return WorkspaceCreated(await _workspace(ctx.db, agency_id, details=True), membership_id)
