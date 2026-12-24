"""The People read model (spec 12, D16): who has access to the caller's workspace, by group.
Runs in the caller's agency scope; row-level security keeps it to that workspace and every
query filters on the scoped agency as well."""

from datetime import UTC, datetime
from math import ceil
from typing import Any, cast

from sqlalchemy import text

from app.access.invites import GROUP_ROLES, invite_expires_at, invite_state
from app.access.schemas import InviteState
from app.auth.deps import Ctx
from app.core.errors import Forbidden, field_error
from app.people.repository import REPLACED_ROLE
from app.people.schemas import PeoplePageOut, PeopleRowOut

PAGE_SIZE = 50
SEARCH_TOO_SHORT = "Type at least 2 characters to search"
_EXPIRED = "m.invite_sent_at <= now() - make_interval(days => :days)"
# The state filter as SQL. `None` is "All", which leaves out removed people.
STATE_SQL: dict[str | None, str] = {
    None: "m.status <> 'removed'",
    "not_invited": "m.status = 'pending' AND m.invite_sent_at IS NULL",
    "invited": f"m.status = 'pending' AND m.invite_sent_at IS NOT NULL AND NOT ({_EXPIRED})",
    "invite_expired": f"m.status = 'pending' AND {_EXPIRED}",
    "active": "m.status = 'active'",
    "removed": f"m.status = 'removed' AND NOT {REPLACED_ROLE}",
}
_FROM = """
    FROM memberships m JOIN users u ON u.id = m.user_id JOIN roles r ON r.id = m.role_id
    WHERE m.agency_id = :a AND r.key = ANY(:roles)
"""
# The name and email this workspace may read (spec 12, D47): the account's once the person
# has accepted here, otherwise what the workspace typed. The search and the order use the
# same values, so neither can be used to learn an account's name.
_NAME = "workspace_person_name(m.agency_id, u.id)"
_EMAIL = "workspace_person_email(m.agency_id, u.id)"
# An erased person keeps their row (the access record) and is never found by a search.
_SEARCH = f"""
      AND u.erased_at IS NULL
      AND ({_NAME} ILIKE :like ESCAPE '!' OR {_EMAIL} ILIKE :like ESCAPE '!')
"""


def _like(q: str) -> str:
    return "%" + q.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def since(row: Any) -> datetime:
    """When the row's current state began: the invite for an invited person, otherwise the
    last change of status (which is also when a person was added without an invite)."""
    if row.status == "pending" and row.invite_sent_at is not None:
        return cast(datetime, row.invite_sent_at)
    return cast(datetime, row.status_changed_at)


async def list_people(
    ctx: Ctx, *, group: str, q: str | None, state: str | None, page: int
) -> PeoplePageOut:
    if group == "team" and not ctx.has("staff.view"):
        raise Forbidden("you cannot see the team")
    q = q.strip() if q else None
    if q is not None and len(q) < 2:
        raise field_error("query", "q", msg=SEARCH_TOO_SHORT)
    group_params: dict[str, Any] = {"a": ctx.agency_id, "roles": GROUP_ROLES[group]}
    days = ctx.invite_rules.valid_days
    where, params = f"{_FROM} AND ({STATE_SQL[state]})", dict(group_params)
    if ":days" in where:
        params["days"] = days
    if q is not None:
        where += _SEARCH
        params["like"] = _like(q)
    total: int = (
        await ctx.db.execute(
            text(f"SELECT count(*) {where}"),  # noqa: S608 - fixed fragments, values are bound
            params,
        )
    ).scalar_one()
    pending: int = (
        await ctx.db.execute(
            text(
                f"SELECT count(*) {_FROM} "  # noqa: S608 - a fixed fragment, values are bound
                "AND m.status = 'pending' AND m.invite_sent_at IS NOT NULL"
            ),
            group_params,
        )
    ).scalar_one()
    rows = await ctx.db.execute(
        text(
            f"""
            SELECT m.id, u.id AS user_id,
                   CASE WHEN u.erased_at IS NULL THEN {_NAME} ELSE '' END AS full_name,
                   CASE WHEN u.erased_at IS NULL THEN {_EMAIL} ELSE '' END AS email,
                   r.key AS role, m.status, m.invite_sent_at, m.status_changed_at,
                   (SELECT count(*) FROM property_landlords pl
                     WHERE pl.agency_id = m.agency_id AND pl.user_id = u.id) AS properties,
                   (SELECT count(DISTINCT tt.tenancy_id) FROM tenancy_tenants tt
                     WHERE tt.agency_id = m.agency_id AND tt.user_id = u.id) AS tenancies
            {where}
            ORDER BY lower(CASE WHEN u.erased_at IS NULL THEN {_NAME} ELSE '' END),
                     CASE WHEN u.erased_at IS NULL THEN {_EMAIL} ELSE u.email::text END, m.id
            LIMIT :lim OFFSET :off
            """  # noqa: S608 - fixed fragments, every value is bound
        ),
        params | {"lim": PAGE_SIZE, "off": (page - 1) * PAGE_SIZE},
    )
    now = datetime.now(UTC)
    items = [
        PeopleRowOut(
            membership_id=r.id,
            user_id=r.user_id,
            full_name=r.full_name,
            email=r.email,
            role=r.role,
            state=cast(
                InviteState, invite_state(r.status, r.invite_sent_at, now=now, valid_days=days)
            ),
            invited_at=r.invite_sent_at if r.status == "pending" else None,
            invite_expires_at=invite_expires_at(r.status, r.invite_sent_at, days),
            since=since(r),
            properties=r.properties,
            tenancies=r.tenancies,
            is_you=r.user_id == ctx.user_id,
        )
        for r in rows
    ]
    return PeoplePageOut(
        items=items,
        page=page,
        total=total,
        total_pages=max(1, ceil(total / PAGE_SIZE)),
        pending=pending,
    )
