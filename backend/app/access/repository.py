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
    agency_kind: str
    user_id: UUID
    role_key: str
    status: str
    # Sub-project 12: the workspace's states, and the invite timing of this membership.
    agency_status: str = "active"
    advertising_status: str = "approved"
    invite_sent_at: datetime | None = None
    status_changed_at: datetime | None = None


@dataclass(frozen=True)
class MemberRow:
    membership_id: UUID
    user_id: UUID
    email: str
    full_name: str
    role_key: str
    status: str
    created_at: datetime
    invite_sent_at: datetime | None = None
    status_changed_at: datetime | None = None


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
    SELECT m.id, m.agency_id,
           CASE WHEN a.kind = 'self_managed' AND r.key NOT IN ('owner_landlord', 'landlord')
                THEN a.public_label ELSE a.name END AS agency_name,
           a.kind AS agency_kind, m.user_id,
           r.key AS role_key, m.status,
           a.status AS agency_status, a.advertising_status,
           m.invite_sent_at, m.status_changed_at
    FROM memberships m
    JOIN agencies a ON a.id = m.agency_id
    JOIN roles r ON r.id = m.role_id
"""


class EmailOwnedByAnotherIdentity(Exception):
    """An unverified email matches a user row that belongs to a different identity."""


class UnverifiedNewIdentity(Exception):
    """A brand-new identity whose email the provider has not verified: no row is created."""


async def find_or_create_user(
    session: AsyncSession, *, sub: str, email: str, full_name: str, email_verified: bool
) -> UserRow:
    """Resolve the user for a Cognito identity without touching an existing profile.

    Match by sub first. Otherwise, a row with the same email (citext, so case-insensitive)
    under a different sub is the same person whose Cognito user was recreated: re-link it to
    the new sub, but only when the email is verified by the provider; an unverified claim
    could belong to anyone, so it is refused (never re-linked, never inserted).
    Only a brand-new person with a verified email gets a row with the typed name
    (self sign-up verifies the email by code before the first login).
    """
    user = await get_user_by_sub(session, sub)
    if user is not None:
        return user
    user = await _relink_or_refuse(session, sub=sub, email=email, email_verified=email_verified)
    if user is not None:
        return user
    if not email_verified:
        raise UnverifiedNewIdentity
    row = (
        await session.execute(
            text(
                "INSERT INTO users (cognito_sub, email, full_name) VALUES (:sub, :email, :name) "
                "ON CONFLICT DO NOTHING RETURNING id, cognito_sub, email, full_name"
            ),
            {"sub": sub, "email": email, "name": full_name},
        )
    ).one_or_none()
    if row is not None:
        return UserRow(*row)
    # Lost a race with a concurrent insert of the same identity.
    user = await get_user_by_sub(session, sub) or await _relink_or_refuse(
        session, sub=sub, email=email, email_verified=email_verified
    )
    if user is None:  # pragma: no cover - conflicting row vanished mid-transaction
        raise RuntimeError("user not resolvable after insert conflict")
    return user


async def _relink_or_refuse(
    session: AsyncSession, *, sub: str, email: str, email_verified: bool
) -> UserRow | None:
    if not email_verified:
        if await get_user_by_email(session, email) is not None:
            raise EmailOwnedByAnotherIdentity
        return None
    row = (
        await session.execute(
            text(
                "UPDATE users SET cognito_sub = :sub, updated_at = now() "
                "WHERE email = :email RETURNING id, cognito_sub, email, full_name"
            ),
            {"sub": sub, "email": email},
        )
    ).one_or_none()
    return UserRow(*row) if row else None


async def refresh_profile(
    session: AsyncSession, user_id: UUID, *, email: str, full_name: str, email_verified: bool
) -> UserRow:
    """Apply identity-provider claims to the profile (login only).

    The name only fills an empty one: people change their own on the profile page, and the
    provider keeps the name an inviter once typed. The email changes only when the provider
    marks it verified and no other user owns it.
    """
    row = (
        await session.execute(
            text(
                """
                UPDATE users SET
                  full_name = CASE WHEN full_name = '' THEN CAST(:name AS text)
                                   ELSE full_name END,
                  email = CASE WHEN CAST(:verified AS boolean) AND NOT EXISTS (
                                 SELECT 1 FROM users o
                                 WHERE o.email = CAST(:email AS citext) AND o.id <> users.id)
                               THEN CAST(:email AS citext) ELSE email END,
                  updated_at = now()
                WHERE id = :id
                RETURNING id, cognito_sub, email, full_name
                """
            ),
            {"id": user_id, "name": full_name, "email": email, "verified": email_verified},
        )
    ).one()
    return UserRow(*row)


async def set_full_name(session: AsyncSession, user_id: UUID, full_name: str) -> None:
    await session.execute(
        text("UPDATE users SET full_name = :n, updated_at = now() WHERE id = :id"),
        {"id": user_id, "n": full_name},
    )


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


async def get_membership(
    session: AsyncSession, membership_id: UUID, *, for_update: bool = False
) -> MembershipRow | None:
    """`for_update` locks the membership row until the transaction ends, so two requests
    acting on it at once (two resends, a resend and a restore) take turns."""
    lock = " FOR UPDATE OF m" if for_update else ""
    row = (
        await session.execute(
            text(_MEMBERSHIP_SELECT + " WHERE m.id = :id" + lock), {"id": membership_id}
        )
    ).one_or_none()
    return MembershipRow(*row) if row else None


async def activate_pending(
    session: AsyncSession, user_id: UUID, valid_days: int, *, only: UUID | None = None
) -> list[tuple[UUID, UUID]]:
    """Activate the user's invites that have not expired (all of them, or just `only`);
    returns (membership_id, agency_id) pairs. A row with no `invite_sent_at` was added
    without an invite and is left alone (spec 12, D24). An invite into a suspended workspace
    is left pending: it waits for the workspace to be reinstated and can still expire
    meanwhile (spec 12, D45)."""
    rows = await session.execute(
        text(
            "UPDATE memberships m SET status = 'active', updated_at = now() "
            "FROM agencies a "
            "WHERE a.id = m.agency_id AND a.status = 'active' "
            "AND m.user_id = :u AND m.status = 'pending' "
            "AND m.invite_sent_at > now() - make_interval(days => :days) "
            "AND (CAST(:only AS uuid) IS NULL OR m.id = CAST(:only AS uuid)) "
            "RETURNING m.id, m.agency_id"
        ),
        {"u": user_id, "days": valid_days, "only": only},
    )
    return [(r[0], r[1]) for r in rows]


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
    session: AsyncSession,
    *,
    agency_id: UUID,
    user_id: UUID,
    role_key: str,
    invited_by: UUID | None,
    sent: bool = True,
    typed_name: str = "",
    typed_email: str = "",
) -> MembershipRow:
    """Insert the membership as pending, or bring a removed one back as pending. `sent` says
    an invite goes out now, which starts its days; without it a new or returning row is "not
    invited" (spec 12, D24) and a waiting one keeps the time of its last invite. An active
    membership is left as it is.

    `typed_name` and `typed_email` are what the inviter typed: all the workspace reads about
    the person until they accept (spec 12, D47). The latest typed values win; the trigger
    memberships_accepted blanks them on a row that was ever accepted."""
    membership_id = (
        await session.execute(
            text(
                """
                INSERT INTO memberships (agency_id, user_id, role_id, status, invited_by,
                                         invite_sent_at, invite_full_name, invite_email)
                VALUES (:a, :u, (SELECT id FROM roles WHERE key = :r), 'pending', :by,
                        CASE WHEN CAST(:sent AS boolean) THEN now() END,
                        CAST(:name AS text), CAST(:email AS text))
                ON CONFLICT (agency_id, user_id, role_id) DO UPDATE SET
                  status = CASE WHEN memberships.status = 'removed' THEN 'pending'
                                ELSE memberships.status END,
                  removed_by_retention = false,
                  invited_by = EXCLUDED.invited_by,
                  invite_sent_at = CASE
                    WHEN memberships.status = 'active' THEN memberships.invite_sent_at
                    WHEN CAST(:sent AS boolean) THEN now()
                    WHEN memberships.status = 'removed' THEN NULL
                    ELSE memberships.invite_sent_at END,
                  invite_full_name = CASE WHEN EXCLUDED.invite_full_name <> ''
                    THEN EXCLUDED.invite_full_name ELSE memberships.invite_full_name END,
                  invite_email = CASE WHEN EXCLUDED.invite_email <> ''
                    THEN EXCLUDED.invite_email ELSE memberships.invite_email END,
                  updated_at = now()
                RETURNING id
                """
            ),
            {
                "a": agency_id,
                "u": user_id,
                "r": role_key,
                "by": invited_by,
                "sent": sent,
                "name": typed_name.strip()[:200],
                "email": typed_email.strip().lower()[:320],
            },
        )
    ).scalar_one()
    row = await get_membership(session, membership_id)
    if row is None:  # pragma: no cover - row was just written in this transaction
        raise RuntimeError("membership not visible after upsert")
    return row


async def grant_active_membership(
    session: AsyncSession, *, agency_id: UUID, user_id: UUID, role_key: str, invited_by: UUID | None
) -> UUID:
    """Insert or reactivate a membership as active. Needs the agency scope set. This also
    reactivates a removed membership; callers must decide that deliberately. It does not check
    the role: use access.service.grant_membership, which refuses elevated roles."""
    membership_id: UUID = (
        await session.execute(
            text(
                """
                INSERT INTO memberships (agency_id, user_id, role_id, status, invited_by)
                VALUES (:a, :u, (SELECT id FROM roles WHERE key = :r), 'active', :by)
                ON CONFLICT (agency_id, user_id, role_id) DO UPDATE SET
                  status = 'active',
                  removed_by_retention = false,
                  invited_by = COALESCE(memberships.invited_by, EXCLUDED.invited_by),
                  updated_at = now()
                RETURNING id
                """
            ),
            {"a": agency_id, "u": user_id, "r": role_key, "by": invited_by},
        )
    ).scalar_one()
    return membership_id


async def remove_role_membership(
    session: AsyncSession,
    *,
    agency_id: UUID,
    user_id: UUID,
    role_key: str,
    by_retention: bool = False,
) -> UUID | None:
    """Mark the user's membership with this role as removed; returns its id if one changed.
    by_retention marks a data-retention removal, which does not bar applying again."""
    removed: UUID | None = (
        await session.execute(
            text(
                "UPDATE memberships SET status = 'removed', removed_by_retention = :ret, "
                "updated_at = now() "
                "WHERE agency_id = :a AND user_id = :u "
                "AND role_id = (SELECT id FROM roles WHERE key = :r) AND status <> 'removed' "
                "RETURNING id"
            ),
            {"a": agency_id, "u": user_id, "r": role_key, "ret": by_retention},
        )
    ).scalar_one_or_none()
    return removed


async def set_membership_status(session: AsyncSession, membership_id: UUID, status: str) -> None:
    await session.execute(
        text(
            "UPDATE memberships SET status = :s, removed_by_retention = false, "
            "updated_at = now() WHERE id = :id"
        ),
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
            SELECT m.id, u.id, workspace_person_email(m.agency_id, u.id),
                   workspace_person_name(m.agency_id, u.id), r.key, m.status, m.created_at,
                   m.invite_sent_at, m.status_changed_at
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
                "SELECT m.id, u.id, workspace_person_email(m.agency_id, u.id), "
                "workspace_person_name(m.agency_id, u.id), r.key, m.status, m.created_at, "
                "m.invite_sent_at, m.status_changed_at "
                "FROM memberships m JOIN users u ON u.id = m.user_id "
                "JOIN roles r ON r.id = m.role_id WHERE m.id = :id"
            ),
            {"id": membership_id},
        )
    ).one_or_none()
    return MemberRow(*row) if row else None


async def person_accepted(session: AsyncSession, agency_id: UUID, user_id: UUID) -> bool:
    """Whether the person has ever held access to this workspace: they accepted an invite, or
    the access came from their own act (spec 12, D47). Until then the workspace reads only
    what it typed. Needs the agency scope."""
    accepted: bool = (
        await session.execute(
            text("SELECT workspace_person_accepted(:a, :u)"), {"a": agency_id, "u": user_id}
        )
    ).scalar_one()
    return accepted


async def shown_person(session: AsyncSession, agency_id: UUID, user_id: UUID) -> tuple[str, str]:
    """(name, email) of the person as this workspace may read them (spec 12, D47): the
    account's once they have accepted here, otherwise what the workspace typed."""
    row = (
        await session.execute(
            text("SELECT workspace_person_name(:a, :u), workspace_person_email(:a, :u)"),
            {"a": agency_id, "u": user_id},
        )
    ).one()
    return row[0], row[1]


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


@dataclass(frozen=True)
class Invitee:
    id: UUID
    email: str
    full_name: str
    erased: bool
    signed_in_before: bool
    # False for a person added without an invite whom the provider has never been told
    # about (spec 12, D49): their sign-in identity is made when an invite is first sent.
    has_identity: bool = True


# The `cognito_sub` of a person with no sign-in identity yet. It can never be a provider's
# subject, so nobody can sign in as this row; a sign-in or an invite with the same verified
# email links the row to the real identity (`find_or_create_user`, `link_identity`).
UNLINKED_SUB_PREFIX = "unlinked:"
_INVITEE_SELECT = (
    "SELECT id, email, full_name, erased_at IS NOT NULL, last_login_at IS NOT NULL, "
    "cognito_sub NOT LIKE 'unlinked:%' FROM users "
)


async def invitee_by_email(session: AsyncSession, email: str) -> Invitee | None:
    row = (
        await session.execute(text(_INVITEE_SELECT + "WHERE email = :e"), {"e": email})
    ).one_or_none()
    return Invitee(*row) if row else None


async def invitee_by_id(session: AsyncSession, user_id: UUID) -> Invitee | None:
    row = (
        await session.execute(text(_INVITEE_SELECT + "WHERE id = :u"), {"u": user_id})
    ).one_or_none()
    return Invitee(*row) if row else None


async def create_unlinked_user(session: AsyncSession, email: str) -> UUID:
    """The row for a person added without an invite whom the platform has never seen: no
    name (the workspace's typed name stays on its membership row) and no identity at the
    provider. Returns the id of the row that holds the email, this one or one that another
    request made a moment earlier."""
    created: UUID | None = (
        await session.execute(
            text(
                "INSERT INTO users (cognito_sub, email, full_name) "
                "VALUES (:prefix || gen_random_uuid()::text, :email, '') "
                "ON CONFLICT DO NOTHING RETURNING id"
            ),
            {"prefix": UNLINKED_SUB_PREFIX, "email": email},
        )
    ).scalar_one_or_none()
    if created is not None:
        return created
    existing = await invitee_by_email(session, email)
    if existing is None:  # pragma: no cover - the conflicting row vanished mid-transaction
        raise RuntimeError("user not resolvable after insert conflict")
    return existing.id


async def link_identity(session: AsyncSession, user_id: UUID, sub: str) -> bool:
    """Give a person who had no sign-in identity the one the provider just made (or already
    held) for their email. False when that identity belongs to another person's row."""
    holder = await get_user_by_sub(session, sub)
    if holder is not None:
        return holder.id == user_id
    await session.execute(
        text("UPDATE users SET cognito_sub = :sub, updated_at = now() WHERE id = :u"),
        {"sub": sub, "u": user_id},
    )
    return True


async def touch_last_login(session: AsyncSession, user_id: UUID) -> None:
    await session.execute(
        text("UPDATE users SET last_login_at = now() WHERE id = :u"), {"u": user_id}
    )


async def mark_invite_sent(session: AsyncSession, membership_id: UUID) -> None:
    await session.execute(
        text("UPDATE memberships SET invite_sent_at = now(), updated_at = now() WHERE id = :m"),
        {"m": membership_id},
    )


async def team_role_of(session: AsyncSession, agency_id: UUID, user_id: UUID) -> str | None:
    """The team role (admin or staff) the person holds or is invited to in this agency."""
    role: str | None = (
        await session.execute(
            text(
                "SELECT r.key FROM memberships m JOIN roles r ON r.id = m.role_id "
                "WHERE m.agency_id = :a AND m.user_id = :u AND m.status <> 'removed' "
                "AND r.key IN ('agency_admin', 'agency_staff') LIMIT 1"
            ),
            {"a": agency_id, "u": user_id},
        )
    ).scalar_one_or_none()
    return role


async def membership_invite(
    session: AsyncSession, agency_id: UUID, user_id: UUID, role_key: str
) -> tuple[str, datetime | None] | None:
    """(status, invite_sent_at) of the person's membership with this role, if there is one."""
    row = (
        await session.execute(
            text(
                "SELECT m.status, m.invite_sent_at FROM memberships m "
                "JOIN roles r ON r.id = m.role_id "
                "WHERE m.agency_id = :a AND m.user_id = :u AND r.key = :r"
            ),
            {"a": agency_id, "u": user_id, "r": role_key},
        )
    ).one_or_none()
    return (row[0], row[1]) if row else None
