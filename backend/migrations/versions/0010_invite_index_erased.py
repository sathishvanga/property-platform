"""tenancy invites: erased (blanked) invite rows are left out of the unique invite index

Erasure blanks an invite row's email to ''. With the old predicate a second erased invite
row in the same tenancy collided on (tenancy_id, '').

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

# Placeholder the downgrade gives extra erased invite rows so the old index can be built.
# It holds no personal data (the row id only) and the upgrade turns it back into ''.
PLACEHOLDER = "'erased+' || id::text || '@invalid'"


def upgrade() -> None:
    op.execute("DROP INDEX tenancy_tenants_invite_uq")
    op.execute(
        "CREATE UNIQUE INDEX tenancy_tenants_invite_uq ON tenancy_tenants "
        "(tenancy_id, lower(invite_email)) "
        "WHERE invite_email IS NOT NULL AND invite_email <> ''"
    )
    # Undo the downgrade's placeholders. tenancy_tenants has FORCE ROW LEVEL SECURITY, which
    # binds the owner too (RDS), so lift it for this update.
    op.execute("ALTER TABLE tenancy_tenants NO FORCE ROW LEVEL SECURITY")
    op.execute(
        "UPDATE tenancy_tenants SET invite_email = '' "  # noqa: S608 - constants only
        f"WHERE user_id IS NULL AND invite_full_name = '' AND invite_email = {PLACEHOLDER}"
    )
    op.execute("ALTER TABLE tenancy_tenants FORCE ROW LEVEL SECURITY")


def downgrade() -> None:
    # The 0005 index also covers '', so a tenancy may hold only one erased invite row. The
    # others get a unique placeholder (no personal data; the upgrade reverts it) so this
    # downgrade cannot fail.
    op.execute("ALTER TABLE tenancy_tenants NO FORCE ROW LEVEL SECURITY")
    op.execute(
        f"UPDATE tenancy_tenants SET invite_email = {PLACEHOLDER} "  # noqa: S608
        "WHERE id IN (SELECT id FROM (SELECT id, row_number() OVER "
        "(PARTITION BY tenancy_id ORDER BY created_at, id) AS n FROM tenancy_tenants "
        "WHERE user_id IS NULL AND invite_email = '') AS erased WHERE n > 1)"
    )
    op.execute("ALTER TABLE tenancy_tenants FORCE ROW LEVEL SECURITY")
    op.execute("DROP INDEX tenancy_tenants_invite_uq")
    op.execute(
        "CREATE UNIQUE INDEX tenancy_tenants_invite_uq ON tenancy_tenants "
        "(tenancy_id, lower(invite_email)) WHERE invite_email IS NOT NULL"
    )
