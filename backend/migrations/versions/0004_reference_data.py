"""reference data: extensions, agency slugs, applicant role, new permissions, check types

Revision ID: 0004
Revises: 0003
"""

import re

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

NEW_ROLES = [(5, "applicant", "Applicant")]
NEW_PERMISSIONS = [
    (6, "properties.view", "View properties"),
    (7, "properties.manage", "Create, edit and archive properties and their landlords"),
    (8, "properties.set_approval", "Choose who decides applications for own property"),
    (9, "tenancies.view", "View tenancies"),
    (10, "tenancies.manage", "Create, activate and end tenancies"),
    (11, "listings.manage", "Create and publish listings"),
    (12, "applications.view", "View applications"),
    (13, "applications.review", "Record application checks"),
    (14, "applications.decide", "Approve or reject applications"),
    (15, "applications.apply", "Apply for a listing"),
    (16, "people.view", "View person records"),
    (17, "personal_data.erase", "Erase a person's personal data"),
]
_AGENCY_WIDE = [
    "properties.view",
    "properties.manage",
    "tenancies.view",
    "tenancies.manage",
    "listings.manage",
    "applications.view",
    "applications.review",
    "applications.decide",
    "people.view",
]
NEW_ROLE_PERMISSIONS = {
    "agency_admin": [*_AGENCY_WIDE, "personal_data.erase"],
    "agency_staff": _AGENCY_WIDE,
    "landlord": [
        "properties.view",
        "properties.set_approval",
        "tenancies.view",
        "applications.view",
        "applications.decide",
    ],
    "tenant": ["tenancies.view"],
    "applicant": ["profile.view", "applications.view", "applications.apply"],
}
CHECK_TYPES = [
    (1, "right_to_rent", "Right to Rent", "every_adult", ["england"], 1),
    (2, "affordability", "Affordability", "applicants", [], 2),
    (3, "previous_landlord_reference", "Previous landlord reference", "applicants", [], 3),
    (4, "credit", "Credit check", "applicants", [], 4),
]

# Frozen copy of the slug rule (migrations never import app code).
_NON_SLUG = re.compile(r"[^a-z0-9]+")
_SLUG_MAX = 40


def _slug_base(name: str) -> str:
    base = _NON_SLUG.sub("-", name.lower()).strip("-")[:_SLUG_MAX].strip("-")
    return base if len(base) >= 3 else (base + "-agency").strip("-")


def _unique_slug(name: str, taken: set[str]) -> str:
    base = _slug_base(name)
    candidate, n = base, 1
    while candidate in taken:
        n += 1
        suffix = f"-{n}"
        candidate = base[: _SLUG_MAX - len(suffix)].rstrip("-") + suffix
    taken.add(candidate)
    return candidate


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.execute("ALTER TABLE agencies ADD COLUMN slug text")
    bind = op.get_bind()
    taken: set[str] = set()
    # agencies has FORCE ROW LEVEL SECURITY and no UPDATE policy for the owner, so on RDS
    # (owner is neither superuser nor BYPASSRLS) the backfill would match no rows. Lift it.
    op.execute("ALTER TABLE agencies NO FORCE ROW LEVEL SECURITY")
    rows = bind.execute(sa.text("SELECT id, name FROM agencies ORDER BY created_at, id")).all()
    for agency_id, name in rows:
        bind.execute(
            sa.text("UPDATE agencies SET slug = :s WHERE id = :i"),
            {"s": _unique_slug(name, taken), "i": agency_id},
        )
    op.execute("ALTER TABLE agencies FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE agencies ALTER COLUMN slug SET NOT NULL")
    op.execute("ALTER TABLE agencies ADD CONSTRAINT agencies_slug_key UNIQUE (slug)")
    op.execute(
        "ALTER TABLE agencies ADD CONSTRAINT agencies_slug_format "
        "CHECK (slug ~ '^[a-z0-9-]{3,40}$')"
    )

    for rid, key, name in NEW_ROLES:
        bind.execute(
            sa.text("INSERT INTO roles (id, key, name) VALUES (:i, :k, :n)"),
            {"i": rid, "k": key, "n": name},
        )
    for pid, key, desc in NEW_PERMISSIONS:
        bind.execute(
            sa.text("INSERT INTO permissions (id, key, description) VALUES (:i, :k, :d)"),
            {"i": pid, "k": key, "d": desc},
        )
    for role, perms in NEW_ROLE_PERMISSIONS.items():
        for perm in perms:
            bind.execute(
                sa.text(
                    "INSERT INTO role_permissions (role_id, permission_id) "
                    "SELECT r.id, p.id FROM roles r, permissions p "
                    "WHERE r.key = :r AND p.key = :p"
                ),
                {"r": role, "p": perm},
            )

    op.execute(
        """
        CREATE TABLE check_types (
          id smallint PRIMARY KEY,
          key text NOT NULL UNIQUE,
          name text NOT NULL,
          applies_to text NOT NULL CHECK (applies_to IN ('every_adult', 'applicants')),
          required_in text[] NOT NULL DEFAULT '{}'
            CHECK (required_in <@ ARRAY['england', 'wales', 'scotland', 'northern_ireland']),
          position smallint NOT NULL
        )
        """
    )
    for cid, key, name, applies_to, required_in, position in CHECK_TYPES:
        bind.execute(
            sa.text(
                "INSERT INTO check_types (id, key, name, applies_to, required_in, position) "
                "VALUES (:i, :k, :n, :a, :r, :p)"
            ),
            {
                "i": cid,
                "k": key,
                "n": name,
                "a": applies_to,
                "r": required_in,
                "p": position,
            },
        )
    # Global reference data: read-only to the app, no row-level security.
    op.execute("GRANT SELECT ON check_types TO app_user")


def downgrade() -> None:
    op.execute("REVOKE ALL ON check_types FROM app_user")
    op.execute("DROP TABLE check_types")
    bind = op.get_bind()
    new_keys = [key for _, key, _ in NEW_PERMISSIONS]
    bind.execute(
        sa.text(
            "DELETE FROM role_permissions WHERE permission_id IN "
            "(SELECT id FROM permissions WHERE key = ANY(:k))"
        ),
        {"k": new_keys},
    )
    bind.execute(
        sa.text(
            "DELETE FROM role_permissions WHERE role_id IN "
            "(SELECT id FROM roles WHERE key = 'applicant')"
        )
    )
    bind.execute(sa.text("DELETE FROM permissions WHERE key = ANY(:k)"), {"k": new_keys})
    # Applicant memberships cannot outlive the role they point at. memberships has FORCE
    # ROW LEVEL SECURITY, which also binds the table owner, so lift it for this delete.
    op.execute("ALTER TABLE memberships NO FORCE ROW LEVEL SECURITY")
    bind.execute(
        sa.text(
            "DELETE FROM memberships WHERE role_id IN "
            "(SELECT id FROM roles WHERE key = 'applicant')"
        )
    )
    op.execute("ALTER TABLE memberships FORCE ROW LEVEL SECURITY")
    bind.execute(sa.text("DELETE FROM roles WHERE key = 'applicant'"))
    op.execute("ALTER TABLE agencies DROP CONSTRAINT agencies_slug_format")
    op.execute("ALTER TABLE agencies DROP CONSTRAINT agencies_slug_key")
    op.execute("ALTER TABLE agencies DROP COLUMN slug")
    op.execute("DROP EXTENSION IF EXISTS pg_trgm")
    op.execute("DROP EXTENSION IF EXISTS btree_gist")
