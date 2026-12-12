import uuid
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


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
