"""access schema: agencies, users, roles, permissions, memberships, audit log

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

ROLES = [
    (1, "agency_admin", "Agency admin"),
    (2, "agency_staff", "Agency staff"),
    (3, "landlord", "Landlord"),
    (4, "tenant", "Tenant"),
]
PERMISSIONS = [
    (1, "staff.view", "View agency members"),
    (2, "staff.invite", "Invite people to the agency"),
    (3, "staff.remove", "Remove people from the agency"),
    (4, "audit.view", "View the audit log"),
    (5, "profile.view", "View own profile"),
]
ROLE_PERMISSIONS = {
    "agency_admin": ["staff.view", "staff.invite", "staff.remove", "audit.view", "profile.view"],
    "agency_staff": ["staff.view", "profile.view"],
    "landlord": ["profile.view"],
    "tenant": ["profile.view"],
}

TABLES = [
    """
    CREATE TABLE agencies (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      name text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE users (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      cognito_sub text NOT NULL UNIQUE,
      email citext NOT NULL UNIQUE,
      full_name text NOT NULL DEFAULT '',
      phone text,
      erased_at timestamptz,
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE roles (
      id smallint PRIMARY KEY,
      key text NOT NULL UNIQUE,
      name text NOT NULL
    )
    """,
    """
    CREATE TABLE permissions (
      id smallint PRIMARY KEY,
      key text NOT NULL UNIQUE,
      description text NOT NULL
    )
    """,
    """
    CREATE TABLE role_permissions (
      role_id smallint NOT NULL REFERENCES roles(id),
      permission_id smallint NOT NULL REFERENCES permissions(id),
      PRIMARY KEY (role_id, permission_id)
    )
    """,
    """
    CREATE TABLE memberships (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      agency_id uuid NOT NULL REFERENCES agencies(id),
      user_id uuid NOT NULL REFERENCES users(id),
      role_id smallint NOT NULL REFERENCES roles(id),
      status text NOT NULL CHECK (status IN ('pending', 'active', 'removed')),
      invited_by uuid REFERENCES users(id),
      created_at timestamptz NOT NULL DEFAULT now(),
      updated_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (agency_id, user_id, role_id),
      UNIQUE (agency_id, id)
    )
    """,
    "CREATE INDEX memberships_user_id_idx ON memberships (user_id)",
    """
    CREATE TABLE audit_log (
      id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
      agency_id uuid REFERENCES agencies(id),
      actor_user_id uuid REFERENCES users(id),
      action text NOT NULL,
      target_type text,
      target_id text,
      outcome text NOT NULL CHECK (outcome IN ('allowed', 'denied')),
      request_id text,
      metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
      created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    "CREATE INDEX audit_log_agency_created_idx ON audit_log (agency_id, created_at DESC, id DESC)",
]


def upgrade() -> None:
    # One statement per call: asyncpg cannot run multiple commands in one execute.
    for stmt in TABLES:
        op.execute(stmt)
    bind = op.get_bind()
    for rid, key, name in ROLES:
        bind.execute(
            sa.text("INSERT INTO roles (id, key, name) VALUES (:i, :k, :n)"),
            {"i": rid, "k": key, "n": name},
        )
    for pid, key, desc in PERMISSIONS:
        bind.execute(
            sa.text("INSERT INTO permissions (id, key, description) VALUES (:i, :k, :d)"),
            {"i": pid, "k": key, "d": desc},
        )
    for role, perms in ROLE_PERMISSIONS.items():
        for perm in perms:
            bind.execute(
                sa.text(
                    "INSERT INTO role_permissions (role_id, permission_id) "
                    "SELECT r.id, p.id FROM roles r, permissions p "
                    "WHERE r.key = :r AND p.key = :p"
                ),
                {"r": role, "p": perm},
            )


def downgrade() -> None:
    op.execute(
        "DROP TABLE audit_log, memberships, role_permissions, permissions, roles, users, agencies"
    )
