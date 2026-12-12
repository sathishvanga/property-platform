import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class UserRow:
    id: UUID
    cognito_sub: str
    email: str
    full_name: str


@dataclass(frozen=True)
class MembershipRow:
    id: UUID
    agency_id: UUID
    agency_name: str
    user_id: UUID
    role_key: str
    status: str


@dataclass(frozen=True)
class MemberRow:
    membership_id: UUID
    user_id: UUID
    email: str
    full_name: str
    role_key: str
    status: str
    created_at: datetime


@dataclass(frozen=True)
class AuditRow:
    id: int
    actor_user_id: UUID | None
    action: str
    target_type: str | None
    target_id: str | None
    outcome: str
    created_at: datetime


ADMIN_FLOOR_PERMISSION = "staff.remove"

_MEMBERSHIP_SELECT = """
    SELECT m.id, m.agency_id, a.name AS agency_name, m.user_id, r.key AS role_key, m.status
    FROM memberships m
    JOIN agencies a ON a.id = m.agency_id
    JOIN roles r ON r.id = m.role_id
"""


async def upsert_user(session: AsyncSession, *, sub: str, email: str, full_name: str) -> UserRow:
    row = (
        await session.execute(
            text(
                """
                INSERT INTO users (cognito_sub, email, full_name) VALUES (:sub, :email, :name)
                ON CONFLICT (cognito_sub) DO UPDATE SET
                  email = EXCLUDED.email,
                  full_name = CASE WHEN EXCLUDED.full_name <> '' THEN EXCLUDED.full_name
                                   ELSE users.full_name END,
                  updated_at = now()
                RETURNING id, cognito_sub, email, full_name
                """
            ),
            {"sub": sub, "email": email, "name": full_name},
        )
    ).one()
    return UserRow(*row)


async def get_user(session: AsyncSession, user_id: UUID) -> UserRow | None:
    row = (
        await session.execute(
            text("SELECT id, cognito_sub, email, full_name FROM users WHERE id = :id"),
            {"id": user_id},
        )
    ).one_or_none()
    return UserRow(*row) if row else None


async def get_user_by_email(session: AsyncSession, email: str) -> UserRow | None:
    row = (
        await session.execute(
            text("SELECT id, cognito_sub, email, full_name FROM users WHERE email = :e"),
            {"e": email},
        )
    ).one_or_none()
    return UserRow(*row) if row else None


async def list_user_memberships(session: AsyncSession, user_id: UUID) -> list[MembershipRow]:
    rows = await session.execute(
        text(_MEMBERSHIP_SELECT + " WHERE m.user_id = :u ORDER BY a.name, r.id"), {"u": user_id}
    )
    return [MembershipRow(*r) for r in rows]


async def get_membership(session: AsyncSession, membership_id: UUID) -> MembershipRow | None:
    row = (
        await session.execute(text(_MEMBERSHIP_SELECT + " WHERE m.id = :id"), {"id": membership_id})
    ).one_or_none()
    return MembershipRow(*row) if row else None


async def activate_pending(session: AsyncSession, user_id: UUID) -> int:
    result = await session.execute(
        text(
            "UPDATE memberships SET status = 'active', updated_at = now() "
            "WHERE user_id = :u AND status = 'pending'"
        ),
        {"u": user_id},
    )
    return int(result.rowcount)  # type: ignore[attr-defined]


async def permissions_for_role(session: AsyncSession, role_key: str) -> frozenset[str]:
    rows = await session.execute(
        text(
            "SELECT p.key FROM permissions p JOIN role_permissions rp ON rp.permission_id = p.id "
            "JOIN roles r ON r.id = rp.role_id WHERE r.key = :r"
        ),
        {"r": role_key},
    )
    return frozenset(rows.scalars())


async def upsert_membership(
    session: AsyncSession, *, agency_id: UUID, user_id: UUID, role_key: str, invited_by: UUID | None
) -> MembershipRow:
    membership_id = (
        await session.execute(
            text(
                """
                INSERT INTO memberships (agency_id, user_id, role_id, status, invited_by)
                VALUES (:a, :u, (SELECT id FROM roles WHERE key = :r), 'pending', :by)
                ON CONFLICT (agency_id, user_id, role_id) DO UPDATE SET
                  status = CASE WHEN memberships.status = 'removed' THEN 'pending'
                                ELSE memberships.status END,
                  invited_by = EXCLUDED.invited_by,
                  updated_at = now()
                RETURNING id
                """
            ),
            {"a": agency_id, "u": user_id, "r": role_key, "by": invited_by},
        )
    ).scalar_one()
    row = await get_membership(session, membership_id)
    if row is None:  # pragma: no cover - row was just written in this transaction
        raise RuntimeError("membership not visible after upsert")
    return row


async def set_membership_status(session: AsyncSession, membership_id: UUID, status: str) -> None:
    await session.execute(
        text("UPDATE memberships SET status = :s, updated_at = now() WHERE id = :id"),
        {"s": status, "id": membership_id},
    )


async def count_active_admins(session: AsyncSession, agency_id: UUID) -> int:
    return int(
        (
            await session.execute(
                text(
                    "SELECT count(DISTINCT m.id) FROM memberships m "
                    "JOIN role_permissions rp ON rp.role_id = m.role_id "
                    "JOIN permissions p ON p.id = rp.permission_id "
                    "WHERE m.agency_id = :a AND m.status = 'active' AND p.key = :perm"
                ),
                {"a": agency_id, "perm": ADMIN_FLOOR_PERMISSION},
            )
        ).scalar_one()
    )


async def list_members(
    session: AsyncSession, agency_id: UUID, *, limit: int, after: tuple[datetime, str] | None
) -> list[MemberRow]:
    params: dict[str, Any] = {"a": agency_id, "lim": limit}
    keyset = ""
    if after:
        keyset = "AND (m.created_at, m.id) > (:ts, CAST(:id AS uuid))"
        params.update(ts=after[0], id=after[1])
    rows = await session.execute(
        text(
            f"""
            SELECT m.id, u.id, u.email, u.full_name, r.key, m.status, m.created_at
            FROM memberships m JOIN users u ON u.id = m.user_id JOIN roles r ON r.id = m.role_id
            WHERE m.agency_id = :a AND m.status <> 'removed' {keyset}
            ORDER BY m.created_at, m.id LIMIT :lim
            """  # noqa: S608 - keyset is a fixed string, values are bound
        ),
        params,
    )
    return [MemberRow(*r) for r in rows]


async def get_member(session: AsyncSession, membership_id: UUID) -> MemberRow | None:
    row = (
        await session.execute(
            text(
                "SELECT m.id, u.id, u.email, u.full_name, r.key, m.status, m.created_at "
                "FROM memberships m JOIN users u ON u.id = m.user_id "
                "JOIN roles r ON r.id = m.role_id WHERE m.id = :id"
            ),
            {"id": membership_id},
        )
    ).one_or_none()
    return MemberRow(*row) if row else None


async def insert_audit(
    session: AsyncSession,
    *,
    agency_id: UUID | None,
    actor_user_id: UUID | None,
    action: str,
    outcome: str,
    target_type: str | None = None,
    target_id: str | None = None,
    request_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    await session.execute(
        text(
            "INSERT INTO audit_log (agency_id, actor_user_id, action, target_type, target_id, "
            "outcome, request_id, metadata) VALUES (:a, :u, :act, :tt, :tid, :o, :rid, "
            "CAST(:meta AS jsonb))"
        ),
        {
            "a": agency_id,
            "u": actor_user_id,
            "act": action,
            "tt": target_type,
            "tid": target_id,
            "o": outcome,
            "rid": request_id,
            "meta": json.dumps(metadata or {}),
        },
    )


async def list_audit(
    session: AsyncSession, agency_id: UUID, *, limit: int, after: tuple[datetime, str] | None
) -> list[AuditRow]:
    params: dict[str, Any] = {"a": agency_id, "lim": limit}
    keyset = ""
    if after:
        keyset = "AND (created_at, id) < (:ts, CAST(:id AS bigint))"
        params.update(ts=after[0], id=after[1])
    rows = await session.execute(
        text(
            f"""
            SELECT id, actor_user_id, action, target_type, target_id, outcome, created_at
            FROM audit_log WHERE agency_id = :a {keyset}
            ORDER BY created_at DESC, id DESC LIMIT :lim
            """  # noqa: S608 - keyset is a fixed string, values are bound
        ),
        params,
    )
    return [AuditRow(*r) for r in rows]


async def get_user_by_sub(session: AsyncSession, sub: str) -> UserRow | None:
    row = (
        await session.execute(
            text("SELECT id, cognito_sub, email, full_name FROM users WHERE cognito_sub = :s"),
            {"s": sub},
        )
    ).one_or_none()
    return UserRow(*row) if row else None
