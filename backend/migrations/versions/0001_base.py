"""base: extensions and runtime role

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")
    op.execute(
        """
        DO $$ BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_user') THEN
            CREATE ROLE app_user NOLOGIN;
          END IF;
        END $$
        """
    )
    op.execute("GRANT USAGE ON SCHEMA public TO app_user")
    op.execute("ALTER ROLE app_user SET statement_timeout = '5s'")


def downgrade() -> None:
    # The role is cluster-wide and may be in use; it is intentionally not dropped.
    op.execute("REVOKE USAGE ON SCHEMA public FROM app_user")
