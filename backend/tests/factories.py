import uuid
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine


async def create_agency(
    engine: AsyncEngine, name: str | None = None, slug: str | None = None
) -> UUID:
    async with engine.begin() as conn:
        return (
            await conn.execute(
                text("INSERT INTO agencies (name, slug) VALUES (:n, :s) RETURNING id"),
                {
                    "n": name or f"Agency {uuid.uuid4().hex[:6]}",
                    "s": slug or f"agency-{uuid.uuid4().hex[:12]}",
                },
            )
        ).scalar_one()


async def create_user(
    engine: AsyncEngine,
    email: str | None = None,
    sub: str | None = None,
    full_name: str = "Test User",
) -> UUID:
    async with engine.begin() as conn:
        return (
            await conn.execute(
                text(
                    "INSERT INTO users (cognito_sub, email, full_name) "
                    "VALUES (:s, :e, :f) RETURNING id"
                ),
                {
                    "s": sub or f"sub-{uuid.uuid4()}",
                    "e": email or f"user-{uuid.uuid4().hex[:10]}@example.test",
                    "f": full_name,
                },
            )
        ).scalar_one()


async def create_membership(
    engine: AsyncEngine, agency_id: UUID, user_id: UUID, role_key: str, status: str = "active"
) -> UUID:
    async with engine.begin() as conn:
        # Set the agency so this also works if the migrator is subject to RLS (e.g. on RDS).
        await conn.execute(
            text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency_id)}
        )
        return (
            await conn.execute(
                text(
                    "INSERT INTO memberships (agency_id, user_id, role_id, status) "
                    "VALUES (:a, :u, (SELECT id FROM roles WHERE key = :r), :s) RETURNING id"
                ),
                {"a": agency_id, "u": user_id, "r": role_key, "s": status},
            )
        ).scalar_one()


async def _scoped(conn: AsyncConnection, agency_id: UUID) -> None:
    await conn.execute(text("SELECT set_config('app.agency_id', :a, true)"), {"a": str(agency_id)})


async def create_property(
    engine: AsyncEngine,
    agency_id: UUID,
    *,
    address_line1: str | None = None,
    town: str = "London",
    postcode: str = "E14 5AB",
    jurisdiction: str = "england",
    property_type: str = "flat",
    bedrooms: int = 2,
    bathrooms: int = 1,
    furnishing: str = "furnished",
    approval_authority: str = "landlord",
    reference: str | None = None,
    archived: bool = False,
) -> UUID:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        return (
            await conn.execute(
                text(
                    "INSERT INTO properties (agency_id, reference, address_line1, town, postcode, "
                    "jurisdiction, property_type, bedrooms, bathrooms, furnishing, "
                    "approval_authority, archived_at) VALUES (:a, :ref, :l1, :town, :pc, :j, :pt, "
                    ":bed, :bath, :f, :aa, CASE WHEN :arch THEN now() END) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "ref": reference,
                    "l1": address_line1 or f"{uuid.uuid4().int % 900 + 1} Test Street",
                    "town": town,
                    "pc": postcode,
                    "j": jurisdiction,
                    "pt": property_type,
                    "bed": bedrooms,
                    "bath": bathrooms,
                    "f": furnishing,
                    "aa": approval_authority,
                    "arch": archived,
                },
            )
        ).scalar_one()


async def create_landlord_link(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    user_id: UUID,
    *,
    is_primary: bool = True,
) -> None:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        await conn.execute(
            text(
                "INSERT INTO property_landlords (agency_id, property_id, user_id, is_primary) "
                "VALUES (:a, :p, :u, :prim)"
            ),
            {"a": agency_id, "p": property_id, "u": user_id, "prim": is_primary},
        )


async def create_tenancy(
    engine: AsyncEngine,
    agency_id: UUID,
    property_id: UUID,
    *,
    status: str = "draft",
    start_date: date | None = None,
    end_date: date | None = None,
    rent_pence: int = 185000,
    rent_frequency: str = "monthly",
    notice_period_days: int = 30,
    application_id: UUID | None = None,
) -> UUID:
    start = start_date or date.today()
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        return (
            await conn.execute(
                text(
                    "INSERT INTO tenancies (agency_id, property_id, application_id, status, "
                    "start_date, end_date, rent_pence, rent_frequency, notice_period_days, "
                    "activated_at, ended_on, end_reason) VALUES (:a, :p, :app, :s, :sd, :ed, "
                    ":rent, :freq, :notice, CASE WHEN :s <> 'draft' THEN now() END, "
                    "CASE WHEN :s = 'ended' THEN CAST(:sd AS date) END, "
                    "CASE WHEN :s = 'ended' THEN 'other' END) RETURNING id"
                ),
                {
                    "a": agency_id,
                    "p": property_id,
                    "app": application_id,
                    "s": status,
                    "sd": start,
                    "ed": end_date,
                    "rent": rent_pence,
                    "freq": rent_frequency,
                    "notice": notice_period_days,
                },
            )
        ).scalar_one()


async def add_tenancy_tenant(
    engine: AsyncEngine,
    agency_id: UUID,
    tenancy_id: UUID,
    *,
    user_id: UUID | None = None,
    invite_full_name: str | None = None,
    invite_email: str | None = None,
    is_lead: bool = False,
) -> UUID:
    async with engine.begin() as conn:
        await _scoped(conn, agency_id)
        return (
            await conn.execute(
                text(
                    "INSERT INTO tenancy_tenants (agency_id, tenancy_id, user_id, "
                    "invite_full_name, invite_email, is_lead) VALUES (:a, :t, :u, :n, :e, :lead) "
                    "RETURNING id"
                ),
                {
                    "a": agency_id,
                    "t": tenancy_id,
                    "u": user_id,
                    "n": invite_full_name,
                    "e": invite_email,
                    "lead": is_lead,
                },
            )
        ).scalar_one()


async def audit_rows(
    engine: AsyncEngine, agency_id: UUID, action: str | None = None
) -> list[dict[str, Any]]:
    """Audit rows of one agency, oldest first, as dicts (action, outcome, target_id, metadata)."""
    async with engine.connect() as conn:
        await _scoped(conn, agency_id)
        rows = await conn.execute(
            text(
                "SELECT action, outcome, target_type, target_id, metadata, actor_user_id "
                "FROM audit_log WHERE agency_id = :a AND (CAST(:act AS text) IS NULL "
                "OR action = :act) ORDER BY id"
            ),
            {"a": agency_id, "act": action},
        )
        return [dict(r._mapping) for r in rows]


async def set_user_erased(engine: AsyncEngine, user_id: UUID) -> None:
    """Mark a user as erased the way the erasure service will (test shortcut)."""
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE users SET full_name = '', phone = NULL, erased_at = now(), "
                "email = 'erased+' || id::text || '@invalid' WHERE id = :u"
            ),
            {"u": user_id},
        )
