"""retention: agency ids for maintenance jobs run as app_user (purge-applications)

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

UPGRADE = [
    # Retention removes a lead's applicant membership but must not ban them from applying
    # again; staff removals (flag false) still do. status stays 'removed' either way.
    "ALTER TABLE memberships ADD COLUMN removed_by_retention boolean NOT NULL DEFAULT false",
    # app_user cannot list agencies (RLS). Jobs get the ids only, then scope each transaction
    # to one agency so every row they touch is still filtered by row-level security.
    """
    CREATE FUNCTION agencies_for_maintenance() RETURNS SETOF uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public, pg_temp AS $fn$
        SELECT id FROM agencies ORDER BY id
    $fn$
    """,
    "REVOKE ALL ON FUNCTION agencies_for_maintenance() FROM PUBLIC",
    "GRANT EXECUTE ON FUNCTION agencies_for_maintenance() TO app_user",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    op.execute("DROP FUNCTION agencies_for_maintenance()")
    op.execute("ALTER TABLE memberships DROP COLUMN removed_by_retention")
